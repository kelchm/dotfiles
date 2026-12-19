/**
 * Local inference on the DGX Sparks (home-lab repo: sparks/inference/k8s/README.md).
 * `agentgateway` fronts the Spark inference backends with authenticated
 * OpenAI-compatible chat completions at https://ai.home.kelch.io/v1 (Bearer
 * token from Pi's auth.json `spark` entry or `SPARK_API_KEY`).
 *
 * The Sparks can serve multiple co-resident models and swap them between trials,
 * so the provider lists whatever /v1/models reports in server order (the gateway
 * puts the default model first). Pi's startup model and callers that defer to
 * Pi's default (T3 Code's "Pi default") follow the served catalog automatically.
 */

import { exec } from "node:child_process";
import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const execAsync = promisify(exec);

// Override only with an HTTPS endpoint; plain http:// sends the Bearer token unencrypted.
const BASE_URL = (process.env.SPARK_BASE_URL || "https://ai.home.kelch.io/v1").replace(/\/+$/, "");
// Every Pi start with a configured key waits on this, including off-LAN.
const DISCOVERY_TIMEOUT_MS = 1500;
// Separate budget for `!command` key helpers in auth.json (cached once resolved
// for the process lifetime). Worst-case startup with a hanging helper off-LAN is
// KEY_COMMAND_TIMEOUT_MS + DISCOVERY_TIMEOUT_MS; literal/env keys pay 0 ms here.
const KEY_COMMAND_TIMEOUT_MS = 3000;

const commandCache = new Map<string, string>();

const FREE = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 };

// Pi's thinking levels above off. The server names its efforts the same way.
const LEVELS = ["minimal", "low", "medium", "high", "xhigh", "max"] as const;

type Level = "off" | (typeof LEVELS)[number];
type LevelMap = Record<Level, string | null>;
type InputModality = "text" | "image";

// contextWindow, input, and thinkingLevelMap apply only when the server reports none;
// maxContextWindow caps whatever it reports.
type Entry = {
	name?: string;
	contextWindow?: number;
	maxContextWindow?: number;
	input?: InputModality[];
	thinkingLevelMap?: LevelMap;
	compat?: { supportsMidConvoSystemMessages?: boolean };
};

// GLM has low, high, and max, plus none to disable thinking. The server
// renders medium identically to max, so unsupported/duplicate levels are hidden.
const GLM_LEVELS: LevelMap = {
	off: "none",
	minimal: null,
	low: "low",
	medium: null,
	high: "high",
	xhigh: null,
	max: "max",
};

// Muse-Glimmer-1.5's llama.cpp chat template accepts only low, medium, high,
// and xhigh (rejecting max with HTTP 400 and ignoring none). Hiding the
// unsupported levels lets Pi clamp callers (e.g. defaultThinkingLevel: max)
// cleanly into the supported range.
const GLIMMER_LEVELS: LevelMap = {
	off: null,
	minimal: null,
	low: "low",
	medium: "medium",
	high: "high",
	xhigh: "xhigh",
	max: null,
};

// Backends or gateways may omit model-specific quirks (such as mid-convo system
// message support, or reasoning.supported_efforts on agentgateway v1.8.x), so
// per-model overrides and fallbacks live here.
const KNOWN: Record<string, Entry> = {
	// Not served lately, and its Python server may report nothing beyond the ID,
	// so GLM keeps its window and levels as a fallback.
	"GLM-5.3-Flash-EXL3": {
		name: "GLM-5.3-Flash",
		contextWindow: 850000,
		thinkingLevelMap: GLM_LEVELS,
	},
	// Pi folds a changed prompt section (an edited AGENTS.md, a new skill) into the
	// leading system message unless the model takes system messages mid-conversation,
	// so the whole cached conversation is prefilled again: about 9 minutes at 800K
	// tokens. GLM's template renders a later system message as its own <|system|>
	// turn, and on November 21 the model followed one with the prefix still cached.
	"GLM-5.3-Flash": {
		contextWindow: 1048576,
		thinkingLevelMap: GLM_LEVELS,
		compat: { supportsMidConvoSystemMessages: true },
	},
	// Co-resident llama.cpp backend on spark-2 (512K context, server-capped -n 32768).
	"Muse-Glimmer-1.5": {
		contextWindow: 524288,
		thinkingLevelMap: GLIMMER_LEVELS,
	},
	// The Qwen kit serves a 1,048,576 window, but a 999,874-token prompt stalled
	// both ranks on October 8 where 524,135 completed, so Pi compacts below that.
	"Qwen3.8-Flash-Next": { name: "Qwen3.8-Flash-Next", maxContextWindow: 512000 },
	"Qwen3.8-Flash-Next-INT4-AR": { name: "Qwen3.8-Flash-Next INT4-AR", maxContextWindow: 512000 },
};

// A model whose server reports no window still appears, with one small enough to be safe.
const FALLBACK_CONTEXT_WINDOW = 128000;

// Used only when /v1/models omits architecture.input_modalities and input_types.
// A text-only launch refuses the first image with a clear error, so a wrong guess fails loudly.
const FALLBACK_INPUT: InputModality[] = ["text", "image"];

type Served = {
	id?: unknown;
	context_length?: unknown;
	context_window?: unknown;
	max_model_len?: unknown;
	max_input_tokens?: unknown;
	architecture?: { input_modalities?: unknown };
	input_types?: unknown;
	capabilities?: { reasoning?: unknown };
	supported_parameters?: unknown;
	reasoning?: { supported_efforts?: unknown };
};

function positiveNumber(...values: unknown[]): number | undefined {
	for (const value of values) {
		if (typeof value === "number" && Number.isFinite(value) && value > 0) return value;
	}
	return undefined;
}

function inputModalities(...candidates: unknown[]): InputModality[] | undefined {
	for (const modalities of candidates) {
		if (!Array.isArray(modalities)) continue;
		const found: InputModality[] = [];
		for (const item of modalities) {
			if ((item === "text" || item === "image") && !found.includes(item)) found.push(item);
		}
		if (found.length > 0) return found;
	}
	return undefined;
}

// Offers exactly the server's efforts, each as the Pi level of the same name and
// none/off as off. Names Pi has no level for are dropped.
function levelMap(efforts: unknown): LevelMap | undefined {
	if (!Array.isArray(efforts)) return undefined;
	const offered = (level: string) => (efforts.includes(level) ? level : null);
	const map = { off: offered("none") ?? offered("off") } as LevelMap;
	for (const level of LEVELS) map[level] = offered(level);
	return map;
}

function describe(served: Served & { id: string }) {
	const known = Object.hasOwn(KNOWN, served.id) ? KNOWN[served.id] : {};
	const reported = positiveNumber(
		served.context_length,
		served.context_window,
		served.max_model_len,
		served.max_input_tokens,
	);
	const contextWindow = Math.min(
		reported ?? known.contextWindow ?? FALLBACK_CONTEXT_WINDOW,
		known.maxContextWindow ?? Infinity,
	);
	const input =
		inputModalities(served.architecture?.input_modalities, served.input_types) ?? known.input ?? FALLBACK_INPUT;
	const supportsReasoningEffort =
		!Array.isArray(served.supported_parameters) || served.supported_parameters.includes("reasoning_effort");
	const thinkingLevelMap =
		served.capabilities?.reasoning === false
			? undefined
			: (levelMap(served.reasoning?.supported_efforts) ?? known.thinkingLevelMap);
	// Pi cannot ask for thinking without naming a level, so a model with no
	// levels above off (and no generic reasoning_effort support) gets no thinking
	// control and runs at the server's default.
	const reasoning =
		served.capabilities?.reasoning !== false &&
		(thinkingLevelMap !== undefined
			? LEVELS.some((level) => thinkingLevelMap[level] !== null)
			: served.capabilities?.reasoning === true && supportsReasoningEffort);
	return {
		id: served.id,
		name: known.name ?? served.id,
		reasoning,
		...(reasoning && thinkingLevelMap && { thinkingLevelMap }),
		input,
		contextWindow,
		// 0 makes Pi send no output limit, so the server's default applies and is
		// reduced to fit the room left in the window.
		maxTokens: 0,
		cost: FREE,
		...(known.compat && { compat: known.compat }),
	};
}

function expandHome(path: string): string {
	if (path === "~") return homedir();
	if (path.startsWith("~/") || path.startsWith("~\\")) return join(homedir(), path.slice(2));
	return path;
}

function agentDir(): string {
	// Pi forwards --agent-dir into PI_CODING_AGENT_DIR before loading extensions.
	const fromEnv = process.env.PI_CODING_AGENT_DIR?.trim();
	if (fromEnv) return expandHome(fromEnv);
	return join(homedir(), ".pi", "agent");
}

async function resolveConfigValue(
	raw: string,
	signal?: AbortSignal,
	scopedEnv?: Record<string, unknown>,
): Promise<string | undefined> {
	if (raw.startsWith("!")) {
		const cmd = raw.slice(1).trim();
		if (!cmd) return undefined;
		const cached = commandCache.get(cmd);
		if (cached !== undefined) return cached;
		try {
			const { stdout } = await execAsync(cmd, { timeout: KEY_COMMAND_TIMEOUT_MS, signal, windowsHide: true });
			const resolved = stdout.trim();
			if (!resolved) return undefined;
			commandCache.set(cmd, resolved);
			return resolved;
		} catch {
			return undefined;
		}
	}
	let missingEnv = false;
	const expanded = raw.replace(/\$(?:\$|!|\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))/g, (match, braced, bare) => {
		if (match === "$$") return "$";
		if (match === "$!") return "!";
		const name = braced ?? bare;
		const scoped = scopedEnv && Object.hasOwn(scopedEnv, name) ? scopedEnv[name] : undefined;
		if (typeof scoped === "string") return scoped;
		const inherited = process.env[name];
		if (inherited !== undefined) return inherited;
		missingEnv = true;
		return "";
	});
	return missingEnv ? undefined : expanded.trim() || undefined;
}

// Resolves auth.json > $SPARK_API_KEY so /v1/models matches Pi's chat auth
// (ignoring global --api-key and models.json overrides).
async function resolveApiKey(signal?: AbortSignal): Promise<string | undefined> {
	let raw: string;
	try {
		raw = await readFile(join(agentDir(), "auth.json"), "utf8");
	} catch (error) {
		if ((error as NodeJS.ErrnoException)?.code === "ENOENT") {
			return process.env.SPARK_API_KEY?.trim() || undefined;
		}
		return undefined;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return undefined;
	}
	if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return undefined;
	if (!Object.hasOwn(parsed, "spark")) {
		return process.env.SPARK_API_KEY?.trim() || undefined;
	}
	const entry = (parsed as Record<string, unknown>).spark as
		| { type?: unknown; key?: unknown; env?: unknown }
		| null
		| undefined;
	if (!entry || entry.type !== "api_key" || typeof entry.key !== "string") return undefined;
	const scopedEnv =
		entry.env && typeof entry.env === "object" && !Array.isArray(entry.env)
			? (entry.env as Record<string, unknown>)
			: undefined;
	return await resolveConfigValue(entry.key, signal, scopedEnv);
}

async function servedModels(signal?: AbortSignal) {
	const apiKey = await resolveApiKey(signal);
	if (!apiKey) throw new Error("No Spark API key configured");
	const timeout = AbortSignal.timeout(DISCOVERY_TIMEOUT_MS);
	const response = await fetch(`${BASE_URL}/models`, {
		headers: { Authorization: `Bearer ${apiKey}` },
		signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
	});
	if (!response.ok) throw new Error(`${BASE_URL}/models returned HTTP ${response.status}`);
	const data = ((await response.json()) as { data?: Served[] } | null)?.data;
	// An empty list would replace the models on refresh, so a malformed body throws instead.
	if (!Array.isArray(data)) throw new Error(`${BASE_URL}/models returned no data array`);
	return data
		.filter((model): model is Served & { id: string } => typeof model?.id === "string" && model.id.length > 0)
		.map(describe);
}

export default async function (pi: ExtensionAPI) {
	// Off the home network, without an API key, or with the Sparks down, there is nothing to offer.
	const models = await servedModels().catch(() => []);
	if (models.length === 0) return;
	pi.registerProvider("spark", {
		baseUrl: BASE_URL,
		api: "openai-completions",
		// Pi prefers a stored `spark` key in auth.json and falls back to $SPARK_API_KEY.
		apiKey: "$SPARK_API_KEY",
		models,
		refreshModels: (context) => servedModels(context.signal),
	});
}
