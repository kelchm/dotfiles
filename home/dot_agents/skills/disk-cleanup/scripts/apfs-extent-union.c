/*
 * Read-only APFS physical extent union helper (macOS).
 *
 * Measures unique physical data-fork bytes across one or more paths using
 * SEEK_DATA/SEEK_HOLE and F_LOG2PHYS_EXT, deduplicating both untouched and
 * partially modified APFS clones as well as hard links within the given set.
 *
 * Build on demand into a temporary directory:
 *   cc -O2 -Wall -Wextra -Werror apfs-extent-union.c -o /tmp/apfs-extent-union
 *
 * Caveats:
 * - Only deduplicates extents within the provided paths (extents shared with
 *   paths or snapshots outside the set are not excluded).
 * - Skips SF_DATALESS cloud placeholders without downloading them.
 * - Counts UF_COMPRESSED (decmpfs) files separately because compressed data
 *   lives outside data-fork extents reported by F_LOG2PHYS_EXT.
 * - Exits non-zero when traversal or extent-mapping errors make results partial.
 */
#include <errno.h>
#include <fcntl.h>
#include <fts.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct {
    dev_t dev;
    uint64_t start;
    uint64_t end;
} Extent;

static int cmp_extent(const void *lhs, const void *rhs) {
    const Extent *a = (const Extent *)lhs;
    const Extent *b = (const Extent *)rhs;
    if (a->dev != b->dev) {
        return a->dev < b->dev ? -1 : 1;
    }
    if (a->start != b->start) {
        return a->start < b->start ? -1 : 1;
    }
    if (a->end != b->end) {
        return a->end < b->end ? -1 : 1;
    }
    return 0;
}

static int push_extent(Extent **vec, size_t *len, size_t *cap, dev_t dev, uint64_t start, uint64_t end) {
    if (end <= start) {
        return 0;
    }
    if (*len == *cap) {
        size_t next_cap = *cap ? (*cap * 2) : (1u << 16);
        if (next_cap < *cap || next_cap > SIZE_MAX / sizeof(Extent)) {
            return -1;
        }
        Extent *grown = realloc(*vec, next_cap * sizeof(Extent));
        if (!grown) {
            return -1;
        }
        *vec = grown;
        *cap = next_cap;
    }
    (*vec)[*len].dev = dev;
    (*vec)[*len].start = start;
    (*vec)[*len].end = end;
    (*len)++;
    return 0;
}

static int add_u64(uint64_t *acc, uint64_t delta) {
    if (__builtin_add_overflow(*acc, delta, acc)) {
        return -1;
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <path> [path ...]\n", argv[0]);
        return 2;
    }

    int count = argc - 1;
    uint64_t *alloc_bytes = calloc((size_t)count, sizeof(uint64_t));
    if (!alloc_bytes) {
        perror("calloc");
        return 1;
    }

    Extent *extents = NULL;
    size_t ext_len = 0;
    size_t ext_cap = 0;
    long files = 0;
    long compressed = 0;
    uint64_t compressed_alloc = 0;
    long dataless = 0;
    long errors = 0;
    long mapping_errors = 0;
    uint64_t unmapped_bytes = 0;

    for (int i = 0; i < count; i++) {
        char *paths[2] = {argv[i + 1], NULL};
        FTS *tree = fts_open(paths, FTS_PHYSICAL | FTS_XDEV, NULL);
        if (!tree) {
            errors++;
            continue;
        }
        FTSENT *entry;
        for (;;) {
            errno = 0;
            entry = fts_read(tree);
            if (entry == NULL) {
                if (errno != 0) {
                    errors++;
                }
                break;
            }
            if (entry->fts_info == FTS_DNR || entry->fts_info == FTS_ERR || entry->fts_info == FTS_NS) {
                errors++;
                continue;
            }
            if (entry->fts_info != FTS_F) {
                continue;
            }
            const struct stat *st = entry->fts_statp;
            if (st->st_flags & SF_DATALESS) {
                dataless++;
                continue;
            }
            uint64_t file_alloc = st->st_blocks > 0 ? ((uint64_t)st->st_blocks * 512ULL) : 0ULL;
            (void)add_u64(&alloc_bytes[i], file_alloc);
            if (st->st_flags & UF_COMPRESSED) {
                compressed++;
                (void)add_u64(&compressed_alloc, file_alloc);
                continue;
            }
            if (st->st_size <= 0) {
                files++;
                continue;
            }

            int fd = open(entry->fts_accpath, O_RDONLY | O_NONBLOCK);
            if (fd < 0) {
                errors++;
                continue;
            }
            files++;

            uint64_t blk = 4096ULL;
            struct statfs sfs;
            if (fstatfs(fd, &sfs) == 0 && sfs.f_bsize > 0 && (sfs.f_bsize & (sfs.f_bsize - 1)) == 0) {
                blk = (uint64_t)sfs.f_bsize;
            }
            uint64_t mask = blk - 1ULL;

            off_t size = st->st_size;
            off_t offset = 0;
            int seek_data_supported = 1;
            while (offset < size) {
                off_t data_start = offset;
                off_t data_end = size;
                if (seek_data_supported) {
                    errno = 0;
                    off_t next_data = lseek(fd, offset, SEEK_DATA);
                    if (next_data < 0) {
                        if (errno == ENXIO) {
                            break;  /* trailing sparse hole to EOF */
                        }
                        if (errno == ENOTSUP || errno == EINVAL) {
                            seek_data_supported = 0;
                        } else {
                            errors++;
                            mapping_errors++;
                            break;
                        }
                    } else {
                        data_start = next_data;
                        off_t next_hole = lseek(fd, data_start, SEEK_HOLE);
                        if (next_hole > data_start && next_hole <= size) {
                            data_end = next_hole;
                        } else if (next_hole < 0 && errno != ENXIO) {
                            errors++;
                            mapping_errors++;
                            break;
                        }
                    }
                }

                off_t pos = data_start;
                int file_failed = 0;
                while (pos < data_end) {
                    struct log2phys l2p;
                    l2p.l2p_flags = 0;
                    l2p.l2p_contigbytes = data_end - pos;
                    l2p.l2p_devoffset = pos;
                    if (fcntl(fd, F_LOG2PHYS_EXT, &l2p) < 0 || l2p.l2p_contigbytes <= 0) {
                        errors++;
                        mapping_errors++;
                        file_failed = 1;
                        break;
                    }
                    if (l2p.l2p_devoffset > 0) {
                        uint64_t raw_start = (uint64_t)l2p.l2p_devoffset;
                        uint64_t raw_len = (uint64_t)l2p.l2p_contigbytes;
                        uint64_t raw_end = 0;
                        uint64_t aligned_end = 0;
                        if (__builtin_add_overflow(raw_start, raw_len, &raw_end) ||
                            __builtin_add_overflow(raw_end, mask, &aligned_end)) {
                            errors++;
                            mapping_errors++;
                            file_failed = 1;
                            break;
                        }
                        uint64_t start = raw_start & ~mask;
                        uint64_t end = aligned_end & ~mask;
                        if (push_extent(&extents, &ext_len, &ext_cap, st->st_dev, start, end) < 0) {
                            perror("realloc");
                            close(fd);
                            fts_close(tree);
                            free(extents);
                            free(alloc_bytes);
                            return 1;
                        }
                    } else if (seek_data_supported) {
                        /* SEEK_DATA reported real data here, e.g. unflushed delayed allocation. */
                        (void)add_u64(&unmapped_bytes, (uint64_t)l2p.l2p_contigbytes);
                    }
                    if (l2p.l2p_contigbytes > data_end - pos) {
                        pos = data_end;
                    } else {
                        pos += l2p.l2p_contigbytes;
                    }
                }
                if (file_failed) {
                    break;
                }
                offset = data_end;
            }
            close(fd);
        }
        fts_close(tree);
    }

    uint64_t union_bytes = 0;
    int overflowed = 0;
    if (ext_len > 0) {
        qsort(extents, ext_len, sizeof(Extent), cmp_extent);
        dev_t cur_dev = extents[0].dev;
        uint64_t cur_end = 0;
        int have_cur = 0;
        for (size_t k = 0; k < ext_len; k++) {
            if (!have_cur || extents[k].dev != cur_dev || extents[k].start > cur_end) {
                cur_dev = extents[k].dev;
                if (add_u64(&union_bytes, extents[k].end - extents[k].start) < 0) {
                    overflowed = 1;
                    break;
                }
                cur_end = extents[k].end;
                have_cur = 1;
            } else if (extents[k].end > cur_end) {
                if (add_u64(&union_bytes, extents[k].end - cur_end) < 0) {
                    overflowed = 1;
                    break;
                }
                cur_end = extents[k].end;
            }
        }
    }
    if (overflowed) {
        fprintf(stderr, "error: total extent bytes overflowed uint64_t\n");
        free(extents);
        free(alloc_bytes);
        return 1;
    }

    const double gib = 1073741824.0;
    for (int i = 0; i < count; i++) {
        printf("%s alloc %.2f GiB (%llu bytes)\n",
               argv[i + 1],
               (double)alloc_bytes[i] / gib,
               (unsigned long long)alloc_bytes[i]);
    }
    printf(
        "files=%ld extents=%zu compressed=%ld (alloc %.2f GiB) dataless=%ld unmapped=%llu errors=%ld (mapping=%ld) UNION=%.2f GiB (%llu bytes)%s\n",
        files,
        ext_len,
        compressed,
        (double)compressed_alloc / gib,
        dataless,
        (unsigned long long)unmapped_bytes,
        errors,
        mapping_errors,
        (double)union_bytes / gib,
        (unsigned long long)union_bytes,
        errors > 0 ? " [INCOMPLETE]" : ""
    );

    free(extents);
    free(alloc_bytes);
    return errors > 0 ? 1 : 0;
}
