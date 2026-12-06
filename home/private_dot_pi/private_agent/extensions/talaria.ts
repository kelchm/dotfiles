/**
 * Local inference on Talaria (Windows, RTX 5080) over the NetBird mesh.
 * Strata (or Basalt) serves OpenAI-compatible chat completions on port 8080,
 * unauthenticated on the trusted NetBird interface (`wt0`).
 *
 * Talaria serves one model at a time and it changes between trials, so the
 * provider lists whatever /v1/models reports instead of a fixed entry.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const BASE_URL = (process.env.TALARIA_BASE_URL || "http://100.64.192.167:8080/v1").replace(/\/+$/, "");
// Every Pi start waits on this, including when Talaria is asleep or NetBird is down.
const DISCOVERY_TIMEOUT_MS = 1500;

const FREE = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 };

// Pi's thinking levels above off.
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

// Qwen4-35B-A3B supports off, low, high, and xhigh (server default: high).
// Strata maps minimal -> off, medium -> high, and max -> xhigh, so the
// duplicate Pi levels are hidden.
const QWEN4_LEVELS: LevelMap = {
	off: "off",
	minimal: null,
	low: "low",
	medium: null,
	high: "high",
	xhigh: "xhigh",
	max: null,
};

// Strata's /v1/models does not include reasoning.supported_efforts, so known
// thinking-level maps live here.
const KNOWN: Record<string, Entry> = {
	"qwen4-35b-a3b-compact": { thinkingLevelMap: QWEN4_LEVELS },
	"qwen4-35b-a3b-balanced": { thinkingLevelMap: QWEN4_LEVELS },
};

// Safe default when a server omits context length from /v1/models.
const FALLBACK_CONTEXT_WINDOW = 65536;

// Used only when /v1/models omits architecture.input_modalities. A text-only
// launch refuses the first image with a clear error, so a wrong guess fails loudly.
const FALLBACK_INPUT: InputModality[] = ["text", "image"];

type Served = {
	id?: unknown;
	context_length?: unknown;
	max_context_length?: unknown;
	max_model_len?: unknown;
	architecture?: { input_modalities?: unknown };
	reasoning?: { supported_efforts?: unknown };
};

function positiveNumber(...values: unknown[]): number | undefined {
	for (const value of values) {
		if (typeof value === "number" && Number.isFinite(value) && value > 0) return value;
	}
	return undefined;
}

function inputModalities(modalities: unknown): InputModality[] | undefined {
	if (!Array.isArray(modalities)) return undefined;
	const found: InputModality[] = [];
	for (const item of modalities) {
		if ((item === "text" || item === "image") && !found.includes(item)) found.push(item);
	}
	return found.length > 0 ? found : undefined;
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

function lookupKnown(id: string): Entry {
	if (Object.hasOwn(KNOWN, id)) return KNOWN[id];
	// Strata and Basalt may serve other Qwen4-35B-A3B quant/profile IDs.
	if (id.toLowerCase().startsWith("qwen4-35b-a3b")) return { thinkingLevelMap: QWEN4_LEVELS };
	return {};
}

function describe(served: Served & { id: string }) {
	const known = lookupKnown(served.id);
	const reported = positiveNumber(served.context_length, served.max_context_length, served.max_model_len);
	const contextWindow = Math.min(
		reported ?? known.contextWindow ?? FALLBACK_CONTEXT_WINDOW,
		known.maxContextWindow ?? Infinity,
	);
	const input = inputModalities(served.architecture?.input_modalities) ?? known.input ?? FALLBACK_INPUT;
	const thinkingLevelMap = levelMap(served.reasoning?.supported_efforts) ?? known.thinkingLevelMap;
	// Pi cannot ask for thinking without naming a level, so a model with no
	// levels above off gets no thinking control and runs at the server's default.
	const reasoning = thinkingLevelMap !== undefined && LEVELS.some((level) => thinkingLevelMap[level] !== null);
	return {
		id: served.id,
		name: known.name ?? served.id,
		reasoning,
		...(reasoning && { thinkingLevelMap }),
		input,
		contextWindow,
		// 0 makes Pi send no output limit, so the server's default applies and is
		// reduced to fit the room left in the window.
		maxTokens: 0,
		cost: FREE,
		...(known.compat && { compat: known.compat }),
	};
}

async function servedModels(signal?: AbortSignal) {
	const timeout = AbortSignal.timeout(DISCOVERY_TIMEOUT_MS);
	const response = await fetch(`${BASE_URL}/models`, {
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
	// Off the NetBird mesh, or with Talaria asleep or down, there is nothing to offer.
	const models = await servedModels().catch(() => []);
	if (models.length === 0) return;
	pi.registerProvider("talaria", {
		baseUrl: BASE_URL,
		api: "openai-completions",
		// The server ignores the key; Pi needs one to list the model.
		apiKey: "none",
		models,
		refreshModels: (context) => servedModels(context.signal),
	});
}
