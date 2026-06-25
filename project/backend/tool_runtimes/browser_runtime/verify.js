
const path = require('path');
const fs = require('fs');

console.log('=== Verification of all modified files ===\n');

// Check each modified file for key features
const checks = [
    {
        file: 'src/types.ts',
        mustContain: [
            'internalIndex: number',
            'tag?: string',
            'selectorHint?: string',
            'xpathHint?: string',
        ],
        mustNotContain: []
    },
    {
        file: 'src/observe/A11ySnapshotBuilder.ts',
        mustContain: [
            "import { createHash } from 'crypto'",
            'generateStableElementId',
            'generateSelectorHint',
            'generateXPathHint',
            'internalIndex',
            'href',
            'src',
            'type',
            'tag',
            'selectorHint',
            'xpathHint',
        ],
        mustNotContain: []
    },
    {
        file: 'src/observe/ElementRegistry.ts',
        mustContain: [
            'register(snapshotId',
            'lookup(snapshotId',
            'getLocatorHints(snapshotId',
            'Map<string, Map<string, InteractiveElement>>',
            'snapshots:',
        ],
        mustNotContain: []
    },
    {
        file: 'src/actions/LocatorResolver.ts',
        mustContain: [
            'selectorHint',
            'xpathHint',
            'buildElementMap',
            'ElementMapEntry',
        ],
        mustNotContain: []
    },
    {
        file: 'src/api/routes.observe.ts',
        mustContain: [
            "from '../observe/ElementRegistry'",
            'elementRegistry.register',
        ],
        mustNotContain: []
    },
    {
        file: 'src/server.ts',
        mustContain: [
            "from './observe/ElementRegistry'",
            "'elementRegistry'",
            'ElementRegistry',
        ],
        mustNotContain: []
    },
];

let allPassed = true;

for (const check of checks) {
    const filePath = path.join(process.cwd(), check.file);
    const code = fs.readFileSync(filePath, 'utf-8');
    console.log('--- ' + check.file + ' ---');

    let filePassed = true;

    for (const must of check.mustContain) {
        const found = code.includes(must);
        console.log('  ["' + must + '"]: ' + (found ? 'PASS' : 'FAIL'));
        if (!found) {
            filePassed = false;
            allPassed = false;
        }
    }

    console.log('  Result: ' + (filePassed ? 'ALL CHECKS PASSED' : 'SOME CHECKS FAILED'));
    console.log();
}

// Cross-file consistency check
console.log('=== Cross-file consistency checks ===\n');

// Check that types.ts InteractiveElement has all required fields
const typesCode = fs.readFileSync(path.join(process.cwd(), 'src/types.ts'), 'utf-8');
const builderCode = fs.readFileSync(path.join(process.cwd(), 'src/observe/A11ySnapshotBuilder.ts'), 'utf-8');

const typesInterface = typesCode.match(/export interface InteractiveElement\s*\{([\s\S]*?)\}/);
const builderInterface = builderCode.match(/export interface InteractiveElement\s*\{([\s\S]*?)\}/);

console.log('types.ts InteractiveElement fields:');
if (typesInterface) {
    const fields = typesInterface[1].match(/^\s+(\w+\??):/gm) || [];
    fields.forEach(f => console.log('  ' + f.trim()));
}

console.log('\nA11ySnapshotBuilder.ts InteractiveElement fields:');
if (builderInterface) {
    const fields = builderInterface[1].match(/^\s+(\w+\??):/gm) || [];
    fields.forEach(f => console.log('  ' + f.trim()));
}

// Check for e_ hash format generation
console.log('\n=== Stable ID format check ===');
const stableIdPattern = /e_\$\{hash\}|e_[a-f0-9]/;
const hasStableIdFormat = stableIdPattern.test(builderCode);
console.log('Stable ID format (e_${hash}):', hasStableIdFormat ? 'FOUND' : 'NOT FOUND');

// Check SHA-256 hash usage
const hasSha256 = builderCode.includes('sha256');
console.log('SHA-256 usage:', hasSha256 ? 'FOUND' : 'NOT FOUND');

// Check collision handling
const hasCollision = builderCode.includes('usedIds');
console.log('Hash collision handling:', hasCollision ? 'FOUND' : 'NOT FOUND');

console.log('\n=== FINAL RESULT: ' + (allPassed ? 'ALL CHECKS PASSED' : 'SOME CHECKS FAILED') + ' ===');
