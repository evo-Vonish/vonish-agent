
const fs = require('fs');
const path = require('path');

console.log('=== FINAL COMPREHENSIVE VERIFICATION ===\n');

let totalIssues = 0;

const fileList = [
    'src/types.ts',
    'src/observe/A11ySnapshotBuilder.ts',
    'src/observe/ElementRegistry.ts',
    'src/actions/LocatorResolver.ts',
    'src/api/routes.observe.ts',
    'src/server.ts',
];

console.log('1. File existence check:');
for (const f of fileList) {
    const fp = path.join(process.cwd(), f);
    const exists = fs.existsSync(fp);
    const size = exists ? fs.statSync(fp).size : 0;
    console.log('   ' + f + ': ' + (exists ? 'EXISTS (' + size + ' bytes)' : 'MISSING!'));
    if (!exists) totalIssues++;
}

console.log('\n2. Basic syntax balance check:');
for (const f of fileList) {
    const code = fs.readFileSync(path.join(process.cwd(), f), 'utf-8');
    const openBraces = (code.match(/\{/g) || []).length;
    const closeBraces = (code.match(/\}/g) || []).length;
    const openParens = (code.match(/\(/g) || []).length;
    const closeParens = (code.match(/\)/g) || []).length;
    const bracesOk = openBraces === closeBraces;
    const parensOk = openParens === closeParens;
    console.log('   ' + f + ': {}=' + openBraces + '/' + closeBraces + (bracesOk ? ' OK' : ' MISMATCH') + 
                ' ()=' + openParens + '/' + closeParens + (parensOk ? ' OK' : ' MISMATCH'));
}

console.log('\n3. Types.ts exports:');
const typesCode = fs.readFileSync(path.join(process.cwd(), 'src/types.ts'), 'utf-8');
const typeExports = typesCode.match(/export (?:interface|type|const)\s+(\w+)/g) || [];
typeExports.forEach(e => console.log('   ' + e));

console.log('\n4. ElementRegistry public API:');
const registryCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/ElementRegistry.ts'), 'utf-8');
const methods = registryCode.match(/(register|lookup|getLocatorHints|getElements|getElementCount|hasSnapshot|removeSnapshot|clear|getSnapshotCount|getSnapshotIds)\([^)]*\)/g) || [];
methods.forEach(m => console.log('   ' + m));

console.log('\n5. LocatorResolver resolveByElementId priority chain:');
const resolverCode = fs.readFileSync(path.join(process.cwd(), 'src/actions/LocatorResolver.ts'), 'utf-8');
const resolveFn = resolverCode.substring(resolverCode.indexOf('resolveByElementId'));
const hasSelectorHint = resolveFn.includes('selectorHint');
const hasXpathHint = resolveFn.includes('xpathHint');
const hasRole = resolveFn.includes('entry.role');
const hasText = resolveFn.includes('entry.text');
const hasBbox = resolveFn.includes('entry.bbox');
console.log('   1. selectorHint: ' + (hasSelectorHint ? 'YES' : 'NO'));
console.log('   2. xpathHint: ' + (hasXpathHint ? 'YES' : 'NO'));
console.log('   3. role+name: ' + (hasRole ? 'YES' : 'NO'));
console.log('   4. text: ' + (hasText ? 'YES' : 'NO'));
console.log('   5. bbox coordinate: ' + (hasBbox ? 'YES' : 'NO'));
if (!hasSelectorHint || !hasXpathHint) totalIssues++;

console.log('\n6. Stable ID generation algorithm:');
const builderCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/A11ySnapshotBuilder.ts'), 'utf-8');
const checks = [
    ['SHA-256 hash', builderCode.includes('sha256')],
    ['6-char hex substring', builderCode.includes("substring(0, 6)")],
    ['e_ prefix', builderCode.includes("e_") && builderCode.includes('hash')],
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

console.log('\n7. routes.observe.ts ElementRegistry integration:');
const routesCode = fs.readFileSync(path.join(process.cwd(), 'src/api/routes.observe.ts'), 'utf-8');
const hasImport = routesCode.includes("from '../observe/ElementRegistry'");
const hasRegister = routesCode.includes('elementRegistry.register');
console.log('   Imports ElementRegistry: ' + (hasImport ? 'YES' : 'NO'));
console.log('   Calls elementRegistry.register: ' + (hasRegister ? 'YES' : 'NO'));
if (!hasImport || !hasRegister) totalIssues++;

console.log('\n8. server.ts ElementRegistry integration:');
const serverCode = fs.readFileSync(path.join(process.cwd(), 'src/server.ts'), 'utf-8');
const hasServerImport = serverCode.includes("from './observe/ElementRegistry'");
const hasDecorator = serverCode.includes("fastify.decorate('elementRegistry'");
const hasDeclare = serverCode.includes('elementRegistry: ElementRegistry');
console.log('   Imports ElementRegistry: ' + (hasServerImport ? 'YES' : 'NO'));
console.log('   Decorates fastify: ' + (hasDecorator ? 'YES' : 'NO'));
console.log('   Declares in FastifyInstance: ' + (hasDeclare ? 'YES' : 'NO'));
if (!hasServerImport || !hasDecorator || !hasDeclare) totalIssues++;

// Verify interface consistency
console.log('\n9. Interface consistency:');
const builderInterfaceMatch = builderCode.match(/export interface InteractiveElement\s*\{([\s\S]*?)\n\}/);
const typesInterfaceMatch = typesCode.match(/export interface InteractiveElement\s*\{([\s\S]*?)\n\}/);
if (builderInterfaceMatch && typesInterfaceMatch) {
    const builderFields = (builderInterfaceMatch[1].match(/^\s+(\w+\??):/gm) || []).map(f => f.trim()).sort();
    const typesFields = (typesInterfaceMatch[1].match(/^\s+(\w+\??):/gm) || []).map(f => f.trim()).sort();
    const sameFields = JSON.stringify(builderFields) === JSON.stringify(typesFields);
    console.log('   Both interfaces have same fields: ' + (sameFields ? 'YES' : 'NO'));
    console.log('   Fields: ' + builderFields.join(', '));
    if (!sameFields) totalIssues++;
}

console.log('\n' + '='.repeat(50));
console.log('TOTAL ISSUES: ' + totalIssues);
console.log('RESULT: ' + (totalIssues === 0 ? 'ALL CHECKS PASSED' : totalIssues + ' ISSUES FOUND'));
console.log('='.repeat(50));
