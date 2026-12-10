/** DEV-MAN curated model shortlist (researched 2026-11-26).
 * This is a local recommendation catalog, NOT a live Hugging Face search.
 * Unknown model capabilities must never be represented as verified by DEV-MAN.
 * Download sizes are approximate weights, not GPU memory requirements.
 */
export type ModelTask = 'all' | 'rust' | 'frontend' | 'kernel' | 'agent' | 'review';

export type ModelCandidate = {
  id: string;
  name: string;
  ollamaTag: string;
  approximateDownloadGb: number;
  fit16GB: 'comfortable' | 'tight' | 'cpu-offload';
  experimental: boolean;
  provenance: 'Ollama official catalog' | 'Hugging Face model publisher';
  sourceUrl: string;
  strengths: ReadonlyArray<ModelTask>;
  description: string;
  limitation: string;
};

export const MODEL_CANDIDATES: ReadonlyArray<ModelCandidate> = [
  {
    id: 'gemma4-12b',
    name: 'Gemma 4 12B',
    ollamaTag: 'gemma4:12b',
    approximateDownloadGb: 8,
    fit16GB: 'comfortable',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/gemma4',
    strengths: ['rust', 'frontend', 'kernel', 'agent', 'review'],
    description: 'Modern reasoning and coding option; a practical first comparison for Rust/Tauri and Svelte.',
    limitation: 'Agent tool reliability and throughput on your hardware still require local evaluation.'
  },
  {
    id: 'qwen35-9b-q8',
    name: 'Qwen3.5 9B — Q8',
    ollamaTag: 'qwen3.5:9b-q8_0',
    approximateDownloadGb: 10,
    fit16GB: 'comfortable',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/qwen3.5/tags',
    strengths: ['rust', 'frontend', 'agent', 'review'],
    description: 'Strong all-rounder and tool-capable alternative with high-precision quantization.',
    limitation: 'Model supports long context in principle, but actual VRAM requirements depend on loaded context.'
  },
  {
    id: 'qwen25-coder-14b',
    name: 'Qwen2.5-Coder 14B',
    ollamaTag: 'qwen2.5-coder:14b',
    approximateDownloadGb: 9,
    fit16GB: 'comfortable',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/qwen2.5-coder',
    strengths: ['rust', 'frontend', 'kernel', 'review'],
    description: 'Dedicated code generation, code reasoning and code-repair baseline.',
    limitation: 'Older model and shorter documented context than newer generalist models.'
  },
  {
    id: 'bonsai25-27b',
    name: 'Ternary Bonsai 2.5 27B — Q2_0',
    ollamaTag: 'hf.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF:Q2_0',
    approximateDownloadGb: 8.3,
    fit16GB: 'comfortable',
    experimental: true,
    provenance: 'Hugging Face model publisher',
    sourceUrl: 'https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF',
    strengths: ['rust', 'frontend', 'kernel', 'agent', 'review'],
    description: 'New 27B ternary Qwen3.8-family agent model; promising publisher-reported coding benchmarks.',
    limitation: 'The Q2_0 format and installed Ollama 0.40.18 must be tested; not yet verified on this laptop.'
  },
  {
    id: 'gpt-oss-20b',
    name: 'gpt-oss 20B',
    ollamaTag: 'gpt-oss:20b',
    approximateDownloadGb: 14,
    fit16GB: 'tight',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/gpt-oss',
    strengths: ['agent', 'review', 'kernel'],
    description: 'Reasoning and tool-calling comparison model.',
    limitation: '14 GB model leaves limited 16 GB VRAM for KV cache, display use and runtime overhead.'
  },
  {
    id: 'devstral-small2',
    name: 'Devstral Small 2 24B',
    ollamaTag: 'devstral-small-2:24b',
    approximateDownloadGb: 15,
    fit16GB: 'tight',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/devstral-small-2',
    strengths: ['rust', 'frontend', 'agent', 'review'],
    description: 'Purpose-built for multi-file software engineering agents.',
    limitation: '15 GB weights are too tight for comfortable GPU-only context on a 16 GB laptop.'
  },
  {
    id: 'qwen38-27b',
    name: 'Qwen3.8 27B',
    ollamaTag: 'qwen3.8:27b',
    approximateDownloadGb: 18,
    fit16GB: 'cpu-offload',
    experimental: false,
    provenance: 'Ollama official catalog',
    sourceUrl: 'https://ollama.com/library/qwen3.8',
    strengths: ['rust', 'frontend', 'kernel', 'agent', 'review'],
    description: 'Strong recent coding and long-horizon agent model, better suited to more VRAM.',
    limitation: 'Weights exceed 16 GB VRAM; CPU offload likely reduces speed significantly.'
  },
];

const KEYWORDS: Record<ModelTask, ReadonlyArray<string>> = {
  all: [],
  rust: ['rust', 'tauri', 'cargo', 'sqlite', 'backend', 'database'],
  frontend: ['svelte', 'typescript', 'javascript', 'vite', 'frontend', 'ui', 'css', 'interface'],
  kernel: ['kernel', 'android', 'driver', 'linux', 'c++', 'clang', 'firmware', 'rom', 'device tree'],
  agent: ['agent', 'tool', 'autonomous', 'multi-file', 'refactor', 'codebase'],
  review: ['audit', 'review', 'debug', 'security', 'fix', 'test', 'explain'],
};

export function matchingTasks(description: string): ModelTask[] {
  const query = description.trim().toLowerCase().slice(0, 240);
  const tasks = (Object.keys(KEYWORDS) as ModelTask[]).filter(
    task => task !== 'all' && KEYWORDS[task].some(keyword => query.includes(keyword))
  );
  return tasks.length ? tasks : ['rust', 'frontend', 'review'];
}

export function recommendModels(description: string, includeExperimental: boolean): ModelCandidate[] {
  const tasks = matchingTasks(description);
  return MODEL_CANDIDATES
    .filter(model => includeExperimental || !model.experimental)
    .map((model, index) => ({
      model,
      index,
      score: tasks.reduce((n, task) => n + (model.strengths.includes(task) ? 3 : 0), 0)
        + (model.fit16GB === 'comfortable' ? 4 : model.fit16GB === 'tight' ? 0 : -5)
        + (model.id === 'gemma4-12b' ? 1 : 0)
    }))
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .map(item => item.model);
}

export function huggingFaceSearchUrl(description: string): string {
  const search = description.trim().slice(0, 120) || 'coding';
  return `https://huggingface.co/models?search=${encodeURIComponent(search)}`;
}

/** An advisory UI filter; runtime locality is ultimately enforced by Ollama configuration. */
export function isClearlyCloudModel(name: string): boolean {
  const lower = name.trim().toLowerCase();
  return lower.includes(':cloud') || lower.endsWith('-cloud') || lower.startsWith('cloud/');
}
