import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from '../apps/desktop/node_modules/typescript/lib/typescript.js';

const source = readFileSync(new URL('../apps/desktop/src/planRequirements.ts', import.meta.url), 'utf8');
const compiled = ts.transpile(source, { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 });
const { itemAdminRequirement, planAdminRequirement } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

const npmCandidate = { state: 'candidate', install_method: 'npm', requires_admin: false };
const aptCandidate = { state: 'candidate', install_method: 'apt', requires_admin: true };
const installedNpm = { state: 'already_installed', install_method: 'npm', requires_admin: false };

test('npm global plans acknowledge that administrator access is unknown', () => {
  assert.match(planAdminRequirement(false, [npmCandidate]), /May be required/);
  assert.match(itemAdminRequirement(npmCandidate), /may be required/);
});

test('definite administrator requirements take precedence', () => {
  assert.equal(planAdminRequirement(true, [npmCandidate, aptCandidate]), 'Would be required');
  assert.equal(itemAdminRequirement(aptCandidate), 'admin required');
});

test('an installed npm tool alone does not require administrator access', () => {
  assert.equal(planAdminRequirement(false, [installedNpm]), 'Not required by this selection');
});
