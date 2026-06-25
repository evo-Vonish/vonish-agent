
const crypto = require('crypto');

// Test the stable ID generation algorithm
function generateStableElementId(el) {
  const stable = [
    el.role || '',
    el.name || '',
    el.tag || '',
    (el.href || el.src || el.type || ''),
    (el.text || '').substring(0, 50),
  ].join('|');
  const hash = crypto.createHash('sha256').update(stable).digest('hex').substring(0, 6);
  return 'e_' + hash;
}

console.log('=== Stable Element ID Generation Examples ===\n');

const testElements = [
  { role: 'button', name: 'Submit', tag: 'button', type: 'submit', text: 'Submit' },
  { role: 'link', name: 'Learn More', tag: 'a', href: 'https://example.com/about', text: 'Learn More' },
  { role: 'textbox', name: 'Email', tag: 'input', type: 'email', text: '' },
  { role: 'checkbox', name: 'Agree', tag: 'input', type: 'checkbox', text: 'I agree to terms' },
  { role: 'button', name: 'Cancel', tag: 'button', type: 'button', text: 'Cancel' },
  { role: 'combobox', name: 'Country', tag: 'select', text: '' },
  { role: 'link', name: 'Home', tag: 'a', href: '/', text: 'Home' },
  { role: 'button', name: 'Submit', tag: 'button', type: 'submit', text: 'Submit' }, // Duplicate to test stability
];

console.log('Element                              | Stable ID  | Hash Input Preview');
console.log('-------------------------------------|------------|--------------------');

const seen = new Set();
for (const el of testElements) {
  const id = generateStableElementId(el);
  const stable = [
    el.role || '', el.name || '', el.tag || '',
    (el.href || el.src || el.type || ''), (el.text || '').substring(0, 50)
  ].join('|');
  const isDuplicate = seen.has(id);
  seen.add(id);
  const label = (el.name || el.text || el.role).padEnd(36);
  console.log(label + '| ' + id + (isDuplicate ? ' (SAME)' : '') + ' | ' + stable.substring(0, 40) + '...');
}

console.log('\n=== Stability Test (Same element, multiple calls) ===\n');
const el = { role: 'button', name: 'Login', tag: 'button', type: 'submit', text: 'Login' };
const ids = [];
for (let i = 0; i < 5; i++) {
  ids.push(generateStableElementId(el));
}
const allSame = ids.every(id => id === ids[0]);
console.log('Element: Login button');
console.log('Run 1: ' + ids[0]);
console.log('Run 2: ' + ids[1]);
console.log('Run 3: ' + ids[2]);
console.log('Run 4: ' + ids[3]);
console.log('Run 5: ' + ids[4]);
console.log('All IDs identical: ' + allSame);

console.log('\n=== Collision Handling Test ===\n');
// Two different elements that might hash to same value (extremely unlikely with SHA-256)
// Simulate collision by using same ID twice
const usedIds = new Set();
const elements = [
  { role: 'button', name: 'A', tag: 'button', text: 'A' },
  { role: 'button', name: 'A', tag: 'button', text: 'A' }, // Same element
];
for (let i = 0; i < elements.length; i++) {
  let id = generateStableElementId(elements[i]);
  if (usedIds.has(id)) {
    id = id + '_' + (i + 1);
    console.log('Collision detected! Appended index: ' + id);
  } else {
    console.log('Unique ID: ' + id);
  }
  usedIds.add(id);
}

console.log('\n=== Expected Output Format ===\n');
console.log('Example InteractiveElement with stable ID:');
console.log(JSON.stringify({
  id: 'e_3f9a2b',
  internalIndex: 1,
  role: 'button',
  name: 'Submit',
  text: 'Submit',
  tag: 'button',
  selectorHint: 'button[type="submit"]',
  xpathHint: '//button[text()="Submit" or @aria-label="Submit"]',
  bbox: [100, 200, 120, 40],
  visible: true,
  enabled: true,
}, null, 2));
