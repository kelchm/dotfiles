# Polling and batching

## Polling a host

An agent sampled a host's CPU clock every 2 seconds during a benchmark.

**Wrong:** a new connection for every sample. That's about 1,800 connections an hour—adding load to the machine being measured and immediately tripping network IDS port-scan thresholds (often ~5 fresh TCP SYNs to port 22 within 2 minutes) or SSH rate limits.

```sh
while :; do
  ssh host 'cat /sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq'
  sleep 2
done
```

**Right:** one connection, with a bounded loop on the host: 30 samples, then it returns. `set -e` stops it if a sample fails.

```sh
ssh host 'set -e; for i in $(seq 30); do cat /sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq; sleep 2; done'
```

## Several steps

**Wrong:** one connection per step.

```sh
ssh host 'docker ps'
ssh host 'docker logs --tail 50 app'
ssh host 'df -h /var/lib/docker'
```

**Right:** the same steps in one connection.

```sh
ssh host 'docker ps && docker logs --tail 50 app && df -h /var/lib/docker'
```

## Many separate calls

When each step depends on the last one's output, or a script interleaves commands and file transfers, the steps can't go in one `ssh`.

**Wrong:** a fresh connection and login for each call in an investigation or script.

**Right:** define one reusable option set with connection sharing and pass it to every `ssh`, `scp`, and `rsync -e` call for that host. The first call opens a shared master, later calls reuse it, and it closes 5 minutes after the last one. Include `ServerAliveInterval` and `ServerAliveCountMax` when a session could hit a network drop, prime the master once before parallel calls (`ssh "${SSH_OPTS[@]}" host true`), and tear down a stale master with `ssh -O exit`. Use this for the host you're working on, not as a global `Host *` default.

```sh
SSH_OPTS=(
  -o BatchMode=yes
  -o ConnectTimeout=10
  -o ControlMaster=auto
  -o ControlPath=~/.ssh/cm-%C
  -o ControlPersist=5m
  -o ServerAliveInterval=15
  -o ServerAliveCountMax=3
)

ssh "${SSH_OPTS[@]}" host 'docker ps'
scp "${SSH_OPTS[@]}" ./config.yaml host:/tmp/config.yaml
rsync -e "ssh ${SSH_OPTS[*]}" -az ./dist/ host:/srv/app/
ssh "${SSH_OPTS[@]}" host 'docker logs --tail 50 app'

# Close the shared master early (for example before a reboot or if a link wedges):
ssh -O exit -o ControlPath=~/.ssh/cm-%C host
```

In Python (`subprocess.run`), pass the same flags in a shared helper list—OpenSSH expands `~` inside `ControlPath=~/.ssh/cm-%C` itself without a shell:

```python
SSH_OPTS = [
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=10",
    "-o", "ControlMaster=auto",
    "-o", "ControlPath=~/.ssh/cm-%C",
    "-o", "ControlPersist=5m",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=3",
]
```

## Waiting for a host after reboot

`ControlMaster` cannot survive a reboot or reuse a socket while `sshd` is down.

**Wrong:** polling `ssh` (or `nc -z host 22`) every few seconds until the host answers. Even before `sshd` is up, 5+ outbound TCP SYNs to port 22 within 2 minutes trip IDS port-scan rules.

```sh
while ! ssh host 'cat /proc/sys/kernel/random/boot_id'; do
  sleep 4
done
```

**Right:** close any existing master before or right after triggering the reboot, wait an initial boot grace period, optionally wait for non-SSH reachability (`ping -c 1`) where ICMP is allowed, then probe SSH at least 30 seconds apart with a small retry cap and verify `boot_id` changed.

```sh
ssh -O exit -o ControlPath=~/.ssh/cm-%C host 2>/dev/null || true
sleep 45

for attempt in $(seq 8); do
  if ping -c 1 host >/dev/null 2>&1; then
    new_boot=$(ssh -o BatchMode=yes -o ConnectTimeout=10 host 'cat /proc/sys/kernel/random/boot_id' 2>/dev/null || true)
    if [ -n "$new_boot" ] && [ "$new_boot" != "$old_boot" ]; then
      break
    fi
  fi
  sleep 30
done
```

## Auditing copied or pre-written scripts

Before running any script or Python helper you wrote earlier (before live host access) or copied from an existing workflow, scan it for `ssh`, `scp`, and `rsync` calls:

- Convert local `while` / `for` readiness or sampling loops against a running host into a single bounded remote loop, or route them through shared `ControlMaster` options.
- Ensure every remote helper includes `-o BatchMode=yes -o ConnectTimeout=10` and, when called more than once, the shared `ControlMaster` options.
- Check any reboot wait loops for an initial grace period and ≥30s spacing between SSH probes.
