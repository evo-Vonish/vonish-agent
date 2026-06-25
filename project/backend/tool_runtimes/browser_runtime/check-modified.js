
const path = require('path');
const fs = require('fs');

// Check lib files exist
const libDir = path.join(process.cwd(), 'node_modules/typescript/lib');
console.log('TypeScript lib dir exists:', fs.existsSync(libDir));
const libFiles = ['lib.es2022.d.ts', 'lib.dom.d.ts', 'lib.es5.d.ts'];
for (const f of libFiles) {
    const fp = path.join(libDir, f);
    console.log('  ' + f + ':', fs.existsSync(fp) ? 'EXISTS' : 'MISSING');
}

// Try checking just our modified files
const modifiedFiles = [
    'src/types.ts',
    'src/observe/A11ySnapshotBuilder.ts',
    'src/observe/ElementRegistry.ts',
    'src/actions/LocatorResolver.ts',
    'src/api/routes.observe.ts',
    'src/server.ts',
];

console.log('\n--- Checking for syntax and import issues in modified files ---');

for (const file of modifiedFiles) {
    const filePath = path.join(process.cwd(), file);
    try {
        const sourceCode = fs.readFileSync(filePath, 'utf-8');

        // Check for basic syntax issues
        const issues = [];

        // Check import paths exist (relative imports only)
        const importRegex = /import\s+(?:(?:\{[^}]*\}|[^'"{]+)\s+from\s+)?['"]([^'"]+)['"];?/g;
        let match;
        while ((match = importRegex.exec(sourceCode)) !== null) {
            const importPath = match[1];
            if (importPath.startsWith('.')) {
                const dir = path.dirname(filePath);
                const resolvedPath = path.resolve(dir, importPath);
                const possiblePaths = [
                    resolvedPath,
                    resolvedPath + '.ts',
                    resolvedPath + '.tsx',
                    path.join(resolvedPath, 'index.ts'),
                ];
                const exists = possiblePaths.some(p => fs.existsSync(p));
                if (!exists) {
                    // Get line number
                    const linesBefore = sourceCode.substring(0, match.index).split('\n');
                    issues.push('  Line ' + linesBefore.length + ': Import path not found - ' + importPath);
                }
            }
        }

        // Check export consistency
        const exportMatches = sourceCode.match(/export\s+(?:interface|class|function|const)\s+(\w+)/g) || [];

        console.log(file + ':');
        if (issues.length === 0) {
            console.log('  OK - No import issues found');
            console.log('  Exports:', exportMatches.map(e => e.split(/\s+/).pop()).join(', '));
        } else {
            issues.forEach(i => console.log(i));
        }
    } catch (err) {
        console.log(file + ': ERROR - ' + err.message);
    }
}

// Verify InteractiveElement interface consistency
console.log('\n--- Verifying InteractiveElement interface consistency ---');

const typesCode = fs.readFileSync(path.join(process.cwd(), 'src/types.ts'), 'utf-8');
const requiredFields = ['id:', 'internalIndex:', 'role:', 'name?:', 'text?:', 'tag?:', 'selectorHint?:', 'xpathHint?:', 'bbox:', 'visible:', 'enabled:'];
console.log('types.ts InteractiveElement fields:');
for (const field of requiredFields) {
    const found = typesCode.includes(field);
    console.log('  ' + field + ' ' + (found ? 'FOUND' : 'MISSING!'));
}

// Check A11ySnapshotBuilder.ts features
const builderCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/A11ySnapshotBuilder.ts'), 'utf-8');
console.log('\nA11ySnapshotBuilder.ts stable ID features:');
console.log('  createHash import:', builderCode.includes("createHash") && builderCode.includes("crypto") ? 'FOUND' : 'MISSING');
console.log('  generateStableElementId:', builderCode.includes('generateStableElementId') ? 'FOUND' : 'MISSING');
console.log('  e_ prefix format:', builderCode.includes("e_") ? 'FOUND' : 'MISSING');
console.log('  selectorHint generation:', builderCode.includes('generateSelectorHint') ? 'FOUND' : 'MISSING');
console.log('  xpathHint generation:', builderCode.includes('generateXPathHint') ? 'FOUND' : 'MISSING');
console.log('  internalIndex:', builderCode.includes('internalIndex') ? 'FOUND' : 'MISSING');
console.log('  href/src/type extraction:', builderCode.includes('href') && builderCode.includes('src') && builderCode.includes('type') ? 'FOUND' : 'MISSING');

// Check ElementRegistry
const registryCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/ElementRegistry.ts'), 'utf-8');
console.log('\nElementRegistry.ts features:');
console.log('  register method:', registryCode.includes('register(') ? 'FOUND' : 'MISSING');
console.log('  lookup method:', registryCode.includes('lookup(') ? 'FOUND' : 'MISSING');
console.log('  getLocatorHints method:', registryCode.includes('getLocatorHints') ? 'FOUND' : 'MISSING');

// Check LocatorResolver
const resolverCode = fs.readFileSync(path.join(process.cwd(), 'src/actions/LocatorResolver.ts'), 'utf-8');
console.log('\nLocatorResolver.ts features:');
console.log('  selectorHint usage:', resolverCode.includes('selectorHint') ? 'FOUND' : 'MISSING');
console.log('  xpathHint usage:', resolverCode.includes('xpathHint') ? 'FOUND' : 'MISSING');
console.log('  buildElementMap:', resolverCode.includes('buildElementMap') ? 'FOUND' : 'MISSING');

// Check routes.observe.ts
const routesCode = fs.readFileSync(path.join(process.cwd(), 'src/api/routes.observe.ts'), 'utf-8');
console.log('\nroutes.observe.ts features:');
console.log('  elementRegistry import:', routesCode.includes('elementRegistry') ? 'FOUND' : 'MISSING');
console.log('  register call:', routesCode.includes('elementRegistry.register') ? 'FOUND' : 'MISSING');

// Check server.ts
const serverCode = fs.readFileSync(path.join(process.cwd(), 'src/server.ts'), 'utf-8');
console.log('\nserver.ts features:');
console.log('  ElementRegistry import:', serverCode.includes('ElementRegistry') ? 'FOUND' : 'MISSING');
console.log('  elementRegistry decorate:', serverCode.includes("'elementRegistry'") ? 'FOUND' : 'MISSING');

// Cross-reference checks
console.log('\n--- Cross-reference checks ---');
const builderInterface = builderCode.match(/export\s+interface\s+InteractiveElement\s*\{[^}]+\}/s);
const typesInterface = typesCode.match(/export\s+interface\s+InteractiveElement\s*\{[^}]+\}/s);
console.log('InteractiveElement in A11ySnapshotBuilder.ts:', builderInterface ? 'DEFINED' : 'NOT DEFINED (uses import from types)');
console.log('InteractiveElement in types.ts:', typesInterface ? 'DEFINED' : 'NOT DEFINED');

// Check if A11ySnapshotBuilder imports from types.ts or defines locally
const importsFromTypes = builderCode.includes("from '../types'") || builderCode.includes('InteractiveElement') && !builderCode.match(/export\s+interface\s+InteractiveElement/);
console.log('A11ySnapshotBuilder uses types.ts:', importsFromTypes ? 'YES (needs update)' : 'Defines locally');

// Check LocatorResolver imports
console.log('LocatorResolver imports from types:', resolverCode.includes("from '../types'") ? 'YES' : 'NO');

console.log('\nStatic analysis complete');
