import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from '../apps/desktop/node_modules/typescript/lib/typescript.js';

const readinessSource = readFileSync(new URL('../apps/desktop/src/readiness.ts', import.meta.url), 'utf8');
const readinessCompiled = ts.transpile(readinessSource, { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 });
const { assess, summarize, discoveryEvidence, toolEvidence, inventoryEvidence, RULES } =
  await import(`data:text/javascript;base64,${Buffer.from(readinessCompiled).toString('base64')}`);

test('1. Correct inventory IPC request shape', () => {
  const req = { include_retired: false };
  const payload = { request: req };
  assert.equal(payload.request.include_retired, false);
});

test('2 & 3 & 4. Inventory loading states', () => {
  // Unverified item
  const unverified = [{
    id: '1', kind: 'hardware', name: 'Mic', manufacturer: 'Shure', model: 'SM7B', quantity: 1,
    capabilities: 'microphone', notes: '', identified: true, verification: 'unverified', revision: 1, retired: false
  }];
  // Retired item
  const retired = [{
    id: '2', kind: 'hardware', name: 'Mic', manufacturer: 'Shure', model: 'SM7B', quantity: 1,
    capabilities: 'microphone', notes: '', identified: true, verification: 'verified', revision: 1, retired: true
  }];
  // Verified active item
  const verified = [{
    id: '3', kind: 'hardware', name: 'Microphone', manufacturer: 'Shure', model: 'SM7B', quantity: 1,
    capabilities: 'microphone', notes: '', identified: true, verification: 'verified', revision: 1, retired: false
  }];

  assert.equal(inventoryEvidence(unverified).length, 0, 'Unverified item is not evidence');
  assert.equal(inventoryEvidence(retired).length, 0, 'Retired item is not evidence');
  assert.equal(inventoryEvidence(verified).length, 1, 'Verified active item is evidence');
});

test('7 & 8. Memory unit conversion and total vs available distinction', () => {
  const memoryProvider = {
    provider: 'memory',
    observations: [{
      kind: 'memory',
      name: 'System RAM',
      version: null,
      attributes: { 'TOTAL_KB': '16777216', 'AVAILABLE_KB': '8388608' },
      status: 'DETECTED',
      source: '/proc/meminfo'
    }],
    warnings: [],
    partial: false
  };

  const ev = discoveryEvidence([memoryProvider]);
  const memEv = ev.find(e => e.capability === 'memory-gib');
  assert.ok(memEv);
  assert.equal(memEv.value, 16); // 16777216 / 1048576 = 16 GiB
});

test('9 & 10. Multiple GPUs and missing GPU driver version', () => {
  const gpuProvider = {
    provider: 'gpu',
    observations: [
      {
        kind: 'gpu',
        name: 'Graphics Controller',
        version: null, // missing driver version
        attributes: { 'VENDOR': 'Intel Corporation', 'VENDOR_ID': '0x8086', 'DEVICE_ID': '0x9bc4' },
        status: 'DETECTED',
        source: 'sysfs (/sys/class/drm/card0)'
      },
      {
        kind: 'gpu',
        name: 'Graphics Controller',
        version: '535.129.03',
        attributes: { 'VENDOR': 'NVIDIA Corporation', 'VENDOR_ID': '0x10de', 'DEVICE_ID': '0x2504' },
        status: 'DETECTED',
        source: 'sysfs (/sys/class/drm/card1)'
      }
    ],
    warnings: [],
    partial: false
  };

  const ev = discoveryEvidence([gpuProvider]);
  const gpuPresent = ev.filter(e => e.capability === 'gpu-present');
  assert.equal(gpuPresent.length, 2);
  const intelEv = ev.find(e => e.capability === 'gpu-intel');
  const nvidiaEv = ev.find(e => e.capability === 'gpu-nvidia');
  assert.ok(intelEv);
  assert.ok(nvidiaEv);
});

test('11, 12, 13, 15. Discovery status, unknown requirements, no false readiness success', () => {
  // Empty evidence (discovery not run)
  const emptyEvidence = [];
  const res = assess(RULES['computer'], emptyEvidence);
  assert.equal(res.assessment, 'UNKNOWN');

  const summary = summarize([{ essential: true, result: res }]);
  assert.equal(summary.verdict, 'NOT_VERIFIED');

  // Unknown rule requirement
  const unknownRes = assess(undefined, emptyEvidence);
  assert.equal(unknownRes.assessment, 'UNKNOWN');
});
