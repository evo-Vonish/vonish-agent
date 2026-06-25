const ts = require('typescript');
const path = require('path');

const configPath = path.join(process.cwd(), 'tsconfig.json');
const configFile = ts.readConfigFile(configPath, ts.sys.readFile);
const parsedConfig = ts.parseJsonConfigFileContent(configFile.config, ts.sys, process.cwd());

const program = ts.createProgram(parsedConfig.fileNames, parsedConfig.options);
const diagnostics = ts.getPreEmitDiagnostics(program);

let output = '';
for (const diagnostic of diagnostics) {
    if (diagnostic.file) {
        const pos = ts.getLineAndCharacterOfPosition(diagnostic.file, diagnostic.start);
        const message = ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n');
        output += diagnostic.file.fileName + ':' + (pos.line + 1) + ':' + (pos.character + 1) + ': ' + message + '\n';
    } else {
        const message = ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n');
        output += message + '\n';
    }
}

if (output) {
    console.log(output);
    process.exit(1);
} else {
    console.log('TypeScript compilation successful - no errors found');
    process.exit(0);
}
