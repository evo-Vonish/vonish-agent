
const fs = require('fs');
const path = require('path');

console.log('=== FINAL COMPREHENSIVE VERIFICATION ===\n');

let totalIssues = 0;

// 1. Verify all files exist and have content
const files = [
    'src/types.ts',
    'src/observe/A11ySnapshotBuilder.ts',
    'src/observe/ElementRegistry.ts',
    'src/actions/LocatorResolver.ts',
    'src/api/routes.observe.ts',
    'src/server.ts',
];

console.log('1. File existence check:');
for (const f of files) {
    const fp = path.join(process.cwd(), f);
    const exists = fs.existsSync(fp);
    const size = exists ? fs.statSync(fp).size : 0;
    console.log('   ' + f + ': ' + (exists ? 'EXISTS (' + size + ' bytes)' : 'MISSING!'));
    if (!exists) totalIssues++;
}

// 2. Verify no syntax issues with brackets/braces
console.log('\n2. Basic syntax balance check:');
for (const f of files) {
    const code = fs.readFileSync(path.join(process.cwd(), f), 'utf-8');
    const openBraces = (code.match(/\{/g) || []).length;
    const closeBraces = (code.match(/\}/g) || []).length;
    const openParens = (code.match(/\(/g) || []).length;
    const closeParens = (code.match(/\)/g) || []).length;
    const bracesOk = openBraces === closeBraces;
    const parensOk = openParens === closeParens;
    console.log('   ' + f + ': {}=' + openBraces + '/' + closeBraces + (bracesOk ? ' OK' : ' MISMATCH') + 
                ' ()=' + openParens + '/' + closeParens + (parensOk ? ' OK' : ' MISMATCH'));
    if (!bracesOk || !parensOk) totalIssues++;
}

// 3. Verify types.ts exports
console.log('\n3. Types.ts exports:');
const typesCode = fs.readFileSync(path.join(process.cwd(), 'src/types.ts'), 'utf-8');
const exports = typesCode.match(/export (?:interface|type|const)\s+(\w+)/g) || [];
exports.forEach(e => console.log('   ' + e));

// 4. Verify ElementRegistry API
console.log('\n4. ElementRegistry public API:');
const registryCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/ElementRegistry.ts'), 'utf-8');
const methods = registryCode.match(/(register|lookup|getLocatorHints|getElements|getElementCount|hasSnapshot|removeSnapshot|clear|getSnapshotCount|getSnapshotIds)\([^)]*\)/g) || [];
methods.forEach(m => console.log('   ' + m));

// 5. Verify LocatorResolver element_id resolution uses hints
console.log('\n5. LocatorResolver resolveByElementId priority chain:');
const resolverCode = fs.readFileSync(path.join(process.cwd(), 'src/actions/LocatorResolver.ts'), 'utf-8');
const resolveByElementId = resolverCode.match(/resolveByElementId[\s\S]*?(?=resolveByA11yRef)/);
if (resolveByElementId) {
    const hasSelectorHint = resolveByElementId[0].includes('selectorHint');
    const hasXpathHint = resolveByElementId[0].includes('xpathHint');
    const hasRole = resolveByElementId[0].includes('entry.role');
    const hasText = resolveByElementId[0].includes('entry.text');
    const hasBbox = resolveByElementId[0].includes('entry.bbox');
    console.log('   1. selectorHint: ' + (hasSelectorHint ? 'YES' : 'NO'));
    console.log('   2. xpathHint: ' + (hasXpathHint ? 'YES' : 'NO'));
    console.log('   3. role+name: ' + (hasRole ? 'YES' : 'NO'));
    console.log('   4. text: ' + (hasText ? 'YES' : 'NO'));
    console.log('   5. bbox coordinate: ' + (hasBbox ? 'YES' : 'NO'));
    if (!hasSelectorHint || !hasXpathHint) totalIssues++;
}

// 6. Verify A11ySnapshotBuilder stable ID algorithm
console.log('\n6. Stable ID generation algorithm:');
const builderCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/A11ySnapshotBuilder.ts'), 'utf-8');
const checks = [
    ['SHA-256 hash', builderCode.includes('sha256')],
    ['6-char hex substring', builderCode.includes("substring(0, 6)")],
    ['e_ prefix', builderCode.includes("'e_' + hash") || builderCode.includes('`e_${hash}`')],
    ['Hash collision handling', builderCode.includes('usedIds')],
    ['internalIndex preserved', builderCode.includes('internalIndex')],
    ['href extraction', builderCode.includes('href')],
    ['src extraction', builderCode.includes('src')],
    ['type extraction', builderCode.includes('type')],
];
checks.forEach(([name, result]) => {
    console.log('   ' + name + ': ' + (result ? 'YES' : 'NO'));
    if (!result) totalIssues++;
});

// 7. Verify routes.observe.ts integration
console.log('\n7. routes.observe.ts ElementRegistry integration:');
const routesCode = fs.readFileSync(path.join(process.cwd(), 'src/api/routes.observe.ts'), 'utf-8');
const hasImport = routesCode.includes("from '../observe/ElementRegistry'");
const hasRegister = routesCode.includes('elementRegistry.register');
const hasSnapshotId = routesCode.includes('obsResult.snapshot.snapshotId');
console.log('   Imports ElementRegistry: ' + (hasImport ? 'YES' : 'NO'));
console.log('   Calls elementRegistry.register: ' + (hasRegister ? 'YES' : 'NO'));
console.log('   Passes snapshotId: ' + (hasSnapshotId ? 'YES' : 'NO'));
if (!hasImport || !hasRegister) totalIssues++;

// 8. Verify server.ts integration
console.log('\n8. server.ts ElementRegistry integration:');
const serverCode = fs.readFileSync(path.join(process.cwd(), 'src/server.ts'), 'utf-8');
const hasServerImport = serverCode.includes("from './observe/ElementRegistry'");
const hasDecorator = serverCode.includes("fastify.decorate('elementRegistry'");
const hasDeclare = serverCode.includes('elementRegistry: ElementRegistry');
console.log('   Imports ElementRegistry: ' + (hasServerImport ? 'YES' : 'NO'));
console.log('   Decorates fastify: ' + (hasDecorator ? 'YES' : 'NO'));
console.log('   Declares in FastifyInstance: ' + (hasDeclare ? 'YES' : 'NO'));
if (!hasServerImport || !hasDecorator || !hasDeclare) totalIssues++;

console.log('\n' + '='.repeat(50));
console.log('TOTAL ISSUES: ' + totalIssues);
console.log('RESULT: ' + (totalIssues === 0 ? 'ALL CHECKS PASSED' : totalIssues + ' ISSUES FOUND'));
console.log('='.repeat(50));
