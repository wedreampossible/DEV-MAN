// TypeScript mirror of crates/devman-core/src/readiness.rs. It exists only because
// no IPC command may expose the Rust engine yet; keep the two in sync.
export type Assessment =
  | 'SUPPORTED_BY_EVIDENCE' | 'POSSIBLY_SUPPORTED' | 'NEEDS_VALIDATION'
  | 'UNKNOWN' | 'MISSING_OR_NOT_DETECTED' | 'INCOMPATIBLE';
export type EvidenceState = 'detected' | 'not_detected' | 'incompatible';
export type Evidence = { capability: string; state: EvidenceState; value?: number; version?: string; source: string };
export type Alternative = { capability: string; minValue?: number; minVersion?: string };
export type Rule = { alternatives: Alternative[]; related?: string[]; note?: string };
export type Result = { assessment: Assessment; reasons: string[]; sources: string[] };

const order: Assessment[] = ['SUPPORTED_BY_EVIDENCE', 'POSSIBLY_SUPPORTED', 'NEEDS_VALIDATION', 'UNKNOWN', 'MISSING_OR_NOT_DETECTED', 'INCOMPATIBLE'];

function parseVersion(v: string | undefined): number[] | null {
  if (!v) return null;
  const m = v.trim().replace(/^v/, '').match(/^[0-9]+(\.[0-9]+)*/);
  return m ? m[0].split('.').map(Number) : null;
}
function olderThan(have: number[], need: number[]): boolean {
  for (let i = 0; i < Math.max(have.length, need.length); i++) {
    const a = have[i] ?? 0, b = need[i] ?? 0;
    if (a !== b) return a < b;
  }
  return false;
}

function evaluate(alt: Alternative, evidence: Evidence[], reasons: string[], sources: string[]): Assessment {
  const found = evidence.filter(e => e.capability === alt.capability);
  if (found.length === 0) { reasons.push(`No evidence about ${alt.capability} was collected.`); return 'UNKNOWN'; }
  found.forEach(e => sources.push(e.source));
  if (found.some(e => e.state !== found[0].state)) { reasons.push(`Evidence about ${alt.capability} conflicts; verify manually.`); return 'NEEDS_VALIDATION'; }
  const e = found[0];
  if (e.state === 'incompatible') { reasons.push(`${alt.capability} is reported as incompatible.`); return 'INCOMPATIBLE'; }
  if (e.state === 'not_detected') { reasons.push(`${alt.capability} was not detected. Absence from the checked locations does not prove it is not installed.`); return 'MISSING_OR_NOT_DETECTED'; }
  if (alt.minValue !== undefined) {
    if (e.value === undefined) { reasons.push(`${alt.capability} was detected but its amount is unknown.`); return 'NEEDS_VALIDATION'; }
    if (e.value < alt.minValue) { reasons.push(`${alt.capability} is ${e.value}, below the required ${alt.minValue}.`); return 'MISSING_OR_NOT_DETECTED'; }
  }
  if (alt.minVersion !== undefined) {
    const have = parseVersion(e.version), need = parseVersion(alt.minVersion);
    if (!have || !need) { reasons.push(`${alt.capability} version could not be compared with ${alt.minVersion}.`); return 'NEEDS_VALIDATION'; }
    if (olderThan(have, need)) { reasons.push(`${alt.capability} version is older than ${alt.minVersion}.`); return 'MISSING_OR_NOT_DETECTED'; }
  }
  reasons.push(`${alt.capability} was detected.`);
  return 'SUPPORTED_BY_EVIDENCE';
}

export function assess(rule: Rule | undefined, evidence: Evidence[]): Result {
  if (!rule) {
    return { assessment: 'UNKNOWN', reasons: ['No automatic evidence source exists for this requirement. Physical inspection or manual verification is required.'], sources: [] };
  }
  const reasons: string[] = [], sources: string[] = [];
  let best = rule.alternatives.map(a => evaluate(a, evidence, reasons, sources))
    .reduce<Assessment>((x, y) => (order.indexOf(y) < order.indexOf(x) ? y : x), 'UNKNOWN');
  if (rule.alternatives.length === 0) best = 'UNKNOWN';
  if (best === 'UNKNOWN' || best === 'MISSING_OR_NOT_DETECTED') {
    const hint = (rule.related ?? []).find(r => evidence.some(e => e.capability === r && e.state === 'detected'));
    if (hint) { reasons.push(`${hint} was detected, which suggests but does not prove support. Verify it.`); best = 'POSSIBLY_SUPPORTED'; }
  }
  if (rule.note) reasons.push(rule.note);
  return { assessment: best, reasons, sources: [...new Set(sources)].sort() };
}

export type Verdict = 'ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE' | 'GAPS_FOUND' | 'NOT_VERIFIED';
export function summarize(items: { essential: boolean; result: Result }[]): { counts: Record<string, number>; verdict: Verdict } {
  const counts: Record<string, number> = {};
  items.forEach(i => { counts[i.result.assessment] = (counts[i.result.assessment] ?? 0) + 1; });
  const ess = items.filter(i => i.essential);
  const verdict: Verdict = ess.some(i => i.result.assessment === 'MISSING_OR_NOT_DETECTED' || i.result.assessment === 'INCOMPATIBLE')
    ? 'GAPS_FOUND'
    : ess.length > 0 && ess.every(i => i.result.assessment === 'SUPPORTED_BY_EVIDENCE') ? 'ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE' : 'NOT_VERIFIED';
  return { counts, verdict };
}

// ---- Evidence collection from existing read-only IPC outputs ----
export type DiscObservation = { kind: string; name: string; version: string | null; attributes: Record<string, string>; status: string; source: string };
export type DiscProvider = { provider: string; observations: DiscObservation[]; warnings: string[]; partial: boolean };
export type ScannedTool = { key: string; name: string; installed: boolean; version: string | null };

export type InventoryItem = {
  id: string;
  kind: 'hardware' | 'software';
  name: string;
  manufacturer: string;
  model: string;
  quantity: number;
  capabilities: string;
  notes: string;
  identified: boolean;
  verification: 'unverified' | 'verified';
  revision: number;
  retired: boolean;
};

export function discoveryEvidence(providers: DiscProvider[]): Evidence[] {
  const out: Evidence[] = [];
  const obs = (p: string) => providers.find(x => x.provider === p)?.observations ?? [];
  for (const o of obs('cpu')) {
    const n = Number(o.attributes['LOGICAL_CORES']);
    if (Number.isFinite(n) && n > 0) out.push({ capability: 'cpu-cores', state: 'detected', value: n, source: o.source });
  }
  for (const o of obs('memory')) {
    const kb = Number(o.attributes['TOTAL_KB']);
    if (Number.isFinite(kb) && kb > 0) {
      const gib = Math.floor(kb / 1048576);
      out.push({ capability: 'memory-gib', state: 'detected', value: gib, source: o.source });
    }
  }
  const disks = obs('storage').map(o => ({ o, s: Number(o.attributes['SIZE_SECTORS']) })).filter(d => Number.isFinite(d.s) && d.s > 0);
  if (disks.length > 0) {
    const totalGib = Math.floor(disks.reduce((a, d) => a + d.s * 512, 0) / 1073741824);
    out.push({ capability: 'storage-gib', state: 'detected', value: totalGib, source: disks[0].o.source });
  }
  for (const o of obs('os')) {
    if (o.attributes['KERNEL'] && o.attributes['KERNEL'] !== 'UNKNOWN') {
      out.push({ capability: 'os-linux', state: 'detected', version: o.version ?? undefined, source: o.source });
    }
  }
  for (const o of obs('gpu')) {
    if (o.status === 'NOT_DETECTED') continue;
    out.push({ capability: 'gpu-present', state: 'detected', source: o.source });
    const hay = `${o.attributes['VENDOR'] ?? ''} ${o.name}`.toLowerCase();
    const vendor = hay.includes('nvidia') ? 'gpu-nvidia' : hay.includes('amd') || hay.includes('advanced micro') ? 'gpu-amd' : hay.includes('intel') ? 'gpu-intel' : null;
    if (vendor) out.push({ capability: vendor, state: 'detected', source: o.source });
  }
  return out;
}

export function toolEvidence(tools: ScannedTool[]): Evidence[] {
  return tools.map(t => ({
    capability: `tool:${t.key}`,
    state: t.installed ? 'detected' : 'not_detected',
    version: t.version ?? undefined,
    source: 'scan_tools (PATH search)'
  }));
}

/**
 * Derives evidence from owned inventory.
 * IMPORTANT: Retired or unverified components are NEVER treated as verified available hardware.
 * They produce either NotDetected (retired) or are excluded from confirmed detected evidence.
 */
export function inventoryEvidence(items: InventoryItem[]): Evidence[] {
  const out: Evidence[] = [];
  for (const item of items) {
    if (item.retired) continue;
    if (!item.identified || item.verification !== 'verified') continue;
    if (item.quantity <= 0) continue;

    const hay = `${item.name} ${item.model} ${item.capabilities} ${item.notes}`.toLowerCase();
    const src = `Inventory: ${item.name} (${item.manufacturer || 'Generic'} ${item.model || ''}) [Qty: ${item.quantity}]`;

    // Map common keywords to capability tokens
    const match = (kw: string) => hay.includes(kw);
    if (match('mic') || match('microphone')) out.push({ capability: 'item:microphone', state: 'detected', value: item.quantity, source: src });
    if (match('headphone') || match('headset') || match('monitor')) out.push({ capability: 'item:headphones', state: 'detected', value: item.quantity, source: src });
    if (match('camera') || match('webcam') || match('capture card')) out.push({ capability: 'item:camera', state: 'detected', value: item.quantity, source: src });
    if (match('audio interface') || match('mixer') || match('xlr') || match('focusrite')) out.push({ capability: 'item:audio-interface', state: 'detected', value: item.quantity, source: src });
    if (match('usb') && match('cable')) out.push({ capability: 'item:usb-cable', state: 'detected', value: item.quantity, source: src });
    if (match('obs') || match('audacity') || match('ardour') || match('reaper')) out.push({ capability: 'item:recording-software', state: 'detected', value: item.quantity, source: src });
    if (match('ffmpeg') || match('handbrake')) out.push({ capability: 'item:media-tools', state: 'detected', value: item.quantity, source: src });
    if (match('editor') || match('blender') || match('kdenlive') || match('davinci')) out.push({ capability: 'item:editor', state: 'detected', value: item.quantity, source: src });
  }
  return out;
}

// ---- Requirement-key to rule mapping. Unmapped keys stay UNKNOWN. ----
const tool = (key: string): Alternative => ({ capability: `tool:${key}` });
const item = (key: string, minQty: number = 1): Alternative => ({ capability: `item:${key}`, minValue: minQty });

export const RULES: Record<string, Rule> = {
  // Computer & Host
  'computer': { alternatives: [{ capability: 'cpu-cores' }], note: 'Confirms processor was detected; real-time audio/video performance must be validated.' },
  'dev-computer': { alternatives: [{ capability: 'cpu-cores' }], note: 'Development computer CPU detected.' },
  'host': { alternatives: [{ capability: 'cpu-cores' }], note: 'Workstation CPU detected.' },
  'build-host': { alternatives: [{ capability: 'os-linux' }], note: 'Linux detected. Check RAM, CPU, and storage against upstream project guidance.' },
  'os': { alternatives: [{ capability: 'os-linux' }], note: 'Host operating system detected.' },

  // Memory & Storage
  'memory': { alternatives: [{ capability: 'memory-gib', minValue: 16 }], note: 'RAM minimum rule checks total physical memory.' },
  'storage': { alternatives: [{ capability: 'storage-gib' }], note: 'Storage drive detected.' },
  'build-storage': { alternatives: [{ capability: 'storage-gib', minValue: 100 }], note: 'Total detected drive capacity, not current free space.' },
  'recording-storage': { alternatives: [{ capability: 'storage-gib', minValue: 20 }], note: 'Total detected capacity. Ensure sufficient free disk space exists before recording.' },
  'model-storage': { alternatives: [{ capability: 'storage-gib', minValue: 50 }], note: 'Storage for model weights.' },

  // Audio / Video Equipment (from Inventory or Hardware)
  'microphone': { alternatives: [item('microphone')], note: 'Verified microphone in inventory satisfies requirement.' },
  'headphones': { alternatives: [item('headphones')], note: 'Verified headphones or monitors in inventory satisfy requirement.' },
  'audio-interface': { alternatives: [item('audio-interface')], note: 'Audio interface / mixer from verified inventory.' },
  'camera': { alternatives: [item('camera')], note: 'Webcam, camera or capture device from verified inventory.' },
  'extra-inputs': { alternatives: [item('microphone', 2), item('camera', 2)], note: 'Multiple verified audio or video devices in inventory.' },
  'usb-cable': { alternatives: [item('usb-cable')], note: 'USB connection cable.' },

  // Tools & Version Control
  'source-control': { alternatives: [tool('git')] },
  'version-control': { alternatives: [tool('git')] },
  'python': { alternatives: [tool('python')], note: 'Python runtime detected.' },
  'toolchain': { alternatives: [tool('gcc'), tool('rustc')], note: 'Build toolchain detected; project-specific compilers must still be verified.' },

  // GPU & Acceleration
  'gpu': { alternatives: [{ capability: 'gpu-present' }], related: ['gpu-nvidia', 'gpu-amd', 'gpu-intel'], note: 'GPU hardware detected. Software driver and compute capability require validation.' },
  'accelerator': { alternatives: [{ capability: 'gpu-present' }], related: ['gpu-nvidia', 'gpu-amd', 'gpu-intel'] },
  'hardware-encoding': { alternatives: [{ capability: 'hw-encoding' }], related: ['gpu-nvidia', 'gpu-amd', 'gpu-intel'], note: 'Hardware video encoding requires driver and framework validation.' },

  // Media & Streaming
  'recording-software': { alternatives: [tool('obs'), tool('audacity'), item('recording-software')], note: 'Can be satisfied via tool scan or verified software inventory.' },
  'media-tools': { alternatives: [tool('ffmpeg'), item('media-tools')], note: 'Can be satisfied via tool scan or verified software inventory.' },
  'editor': { alternatives: [tool('blender'), item('editor')], note: 'Media editor from PATH scan or verified inventory.' },

  // Mobile / Platform
  'platform-tools': { alternatives: [tool('adb')], note: 'Android platform-tools / ADB.' },
  'device-sources': { alternatives: [tool('git')], note: 'Git detected for downloading device sources.' }
};

export type ActionCategory =
  | 'READY_TO_CONTINUE'
  | 'VERIFY'
  | 'IDENTIFY'
  | 'ACQUIRE'
  | 'CONFIGURE'
  | 'TEST'
  | 'BLOCKED';

export type ActionPriority = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';

export type ActionItem = {
  id: string;
  requirement_id: string;
  title: string;
  explanation: string;
  priority: ActionPriority;
  category: ActionCategory;
  prerequisites: string[];
  evidence_available: string[];
  missing_evidence: string[];
  validation_procedure: string[];
  expected_result: string;
  builder_task_key?: string;
};

export type ValidationProcedure = {
  requirement_key: string;
  steps: string[];
  expected_result: string;
};

export function getValidationProcedure(reqKey: string): ValidationProcedure {
  switch (reqKey) {
    case 'microphone':
      return {
        requirement_key: reqKey,
        steps: [
          'Connect the microphone to an available USB or audio interface port.',
          'Confirm the host OS audio subsystem detects an input device.',
          'Open your recording or testing application (e.g. OBS, Audacity).',
          'Record a 10-second test sample with expected speech levels.',
          'Play back the sample to check for clipping, noise, or dropouts.'
        ],
        expected_result: 'Clear speech recorded without audible distortion, ground hum, or missing channels.'
      };
    case 'camera':
      return {
        requirement_key: reqKey,
        steps: [
          'Connect camera or video capture card via USB or PCIe.',
          'Verify OS driver or v4l2 video loopback device node exists.',
          'Open camera preview tool or OBS video capture source.',
          'Confirm resolution, frame rate, and sensor focus match requirements.'
        ],
        expected_result: 'Stable live video feed at intended resolution without frame stuttering or unexpected latency.'
      };
    case 'gpu':
    case 'accelerator':
      return {
        requirement_key: reqKey,
        steps: [
          'Confirm GPU hardware and kernel driver are recognized by the system.',
          'Check compute runtime availability (e.g. CUDA, ROCm, Vulkan, OpenCL).',
          'Run a minimal compute or graphics diagnostic test under load.',
          'Monitor operating temperatures and power delivery under load.'
        ],
        expected_result: 'GPU executes compute kernels or hardware encoding without kernel panics or thermal throttling.'
      };
    case 'platform-tools':
      return {
        requirement_key: reqKey,
        steps: [
          'Connect the target mobile/embedded device using a data-capable cable.',
          'Enable developer options and USB debugging on the target device.',
          'Authorize the computer\'s RSA host fingerprint on the device prompt.',
          'Run "adb devices" in a terminal and confirm status is "device" (not "unauthorized").'
        ],
        expected_result: 'Device responds with a valid device ID over adb shell without connection drops.'
      };
    case 'recording-software':
      return {
        requirement_key: reqKey,
        steps: [
          'Launch recording software (e.g. OBS Studio, Audacity).',
          'Set output canvas, bitrate, audio sample rate, and target directory.',
          'Execute a short 30-second test recording combining audio and video.',
          'Inspect the generated media file with a media player or analysis tool.'
        ],
        expected_result: 'A playable media container is produced with synchronized audio/video and no lost frames.'
      };
    case 'toolchain':
      return {
        requirement_key: reqKey,
        steps: [
          'Check installed compiler version against project required version.',
          'Compile a minimal hello-world or test program for the target platform.',
          'Verify standard library linking and cross-compilation target presence.'
        ],
        expected_result: 'Compilation completes with exit code 0 and outputs an executable targeting the designated architecture.'
      };
    default:
      return {
        requirement_key: reqKey,
        steps: [
          'Inspect physical markings, model numbers, or software version strings.',
          'Confirm connection, power supply, and compatibility with host system.',
          'Verify functionality with a practical smoke test before project use.'
        ],
        expected_result: 'Component or software operates reliably within project specifications.'
      };
  }
}

export function generateActionItem(
  reqKey: string,
  reqName: string,
  essential: boolean,
  result: Result,
  inventoryAvailable: boolean,
  inventoryVerified: boolean,
  builderTaskKey?: string
): ActionItem {
  const proc = getValidationProcedure(reqKey);
  let priority: ActionPriority;
  let category: ActionCategory;
  let title: string;
  let explanation: string;

  switch (result.assessment) {
    case 'SUPPORTED_BY_EVIDENCE':
      priority = 'LOW';
      category = 'READY_TO_CONTINUE';
      title = `Proceed with ${reqName}`;
      explanation = `Evidence indicates ${reqName} is present and satisfies requirements. Verify specific settings before full-scale use.`;
      break;
    case 'POSSIBLY_SUPPORTED':
      priority = essential ? 'HIGH' : 'MEDIUM';
      category = 'VERIFY';
      title = `Verify capability for ${reqName}`;
      explanation = `System evidence hints that ${reqName} may be supported, but definitive verification is still pending.`;
      break;
    case 'NEEDS_VALIDATION':
      if (inventoryAvailable && !inventoryVerified) {
        priority = essential ? 'HIGH' : 'MEDIUM';
        category = 'VERIFY';
        title = `Validate inventory item for ${reqName}`;
        explanation = `An item matching ${reqName} exists in your inventory but is marked unverified. Verify and test it physically.`;
      } else {
        priority = essential ? 'HIGH' : 'MEDIUM';
        category = 'TEST';
        title = `Perform validation test for ${reqName}`;
        explanation = `Observations for ${reqName} require confirmation through functional testing.`;
      }
      break;
    case 'UNKNOWN':
      if (inventoryAvailable && !inventoryVerified) {
        priority = essential ? 'HIGH' : 'MEDIUM';
        category = 'IDENTIFY';
        title = `Identify equipment for ${reqName}`;
        explanation = `An inventory item matching ${reqName} was found but lacks complete identification or verification. Inspect labels, connectors, and specifications.`;
      } else {
        priority = essential ? 'HIGH' : 'MEDIUM';
        category = 'VERIFY';
        title = `Confirm equipment presence for ${reqName}`;
        explanation = `No automatic evidence is available for ${reqName}. Check physical components or register verified items in inventory.`;
      }
      break;
    case 'MISSING_OR_NOT_DETECTED':
      priority = essential ? 'CRITICAL' : 'MEDIUM';
      category = 'ACQUIRE';
      title = `Acquire or install ${reqName}`;
      explanation = `${reqName} was not detected in PATH, system hardware, or verified inventory. Obtain the component or software to proceed.`;
      break;
    case 'INCOMPATIBLE':
      priority = 'CRITICAL';
      category = 'BLOCKED';
      title = `Resolve incompatibility for ${reqName}`;
      explanation = `Detected configuration for ${reqName} is incompatible with project requirements. Upgrades or alternative parts are required.`;
      break;
  }

  let missing: string[];
  switch (result.assessment) {
    case 'SUPPORTED_BY_EVIDENCE':
      missing = [];
      break;
    case 'POSSIBLY_SUPPORTED':
      missing = ['Direct functional confirmation'];
      break;
    case 'NEEDS_VALIDATION':
      missing = ['Physical test or driver validation'];
      break;
    case 'UNKNOWN':
      missing = ['Hardware or software observation'];
      break;
    case 'MISSING_OR_NOT_DETECTED':
      missing = [`${reqName} not found`];
      break;
    case 'INCOMPATIBLE':
      missing = ['Compatible component replacement'];
      break;
  }

  return {
    id: `action-${reqKey}`,
    requirement_id: reqKey,
    title,
    explanation,
    priority,
    category,
    prerequisites: [],
    evidence_available: result.sources,
    missing_evidence: missing,
    validation_procedure: proc.steps,
    expected_result: proc.expected_result,
    builder_task_key: builderTaskKey
  };
}
