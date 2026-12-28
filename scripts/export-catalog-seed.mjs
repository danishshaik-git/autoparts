/**
 * Reproducibly exports the full merged Galaxy AutoParts sample catalog
 * (45 originalParts from src/data.js + 66 rows from src/expanded-catalog.csv = 111 rows)
 * into backend/data/catalog_seed.csv without modifying src/data.js.
 *
 * Usage (from repo root):
 *   node scripts/export-catalog-seed.mjs
 */

import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import Papa from 'papaparse';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoRoot = path.resolve(__dirname, '..');

const dataJsPath = path.join(repoRoot, 'src', 'data.js');
const expandedCsvPath = path.join(repoRoot, 'src', 'expanded-catalog.csv');
const outputPath = path.join(repoRoot, 'backend', 'data', 'catalog_seed.csv');

const require = createRequire(import.meta.url);
const papaparseUrl = pathToFileURL(require.resolve('papaparse')).href;

const csvRaw = readFileSync(expandedCsvPath, 'utf8');
const dataJsRaw = readFileSync(dataJsPath, 'utf8');

const rewritten = dataJsRaw
  .replace(
    "import Papa from 'papaparse';",
    `import Papa from ${JSON.stringify(papaparseUrl)};`
  )
  .replace(
    "import expandedCatalogCsv from './expanded-catalog.csv?raw';",
    `const expandedCatalogCsv = ${JSON.stringify(csvRaw)};`
  );

if (rewritten === dataJsRaw) {
  throw new Error('Failed to rewrite src/data.js imports for Node execution.');
}

const moduleUrl = `data:text/javascript;base64,${Buffer.from(rewritten, 'utf8').toString('base64')}`;
const { seedParts } = await import(moduleUrl);

const expandedParsed = Papa.parse(csvRaw, {
  header: true,
  dynamicTyping: true,
  skipEmptyLines: true,
});
const expandedCount = expandedParsed.data.length;
const originalCount = seedParts.length - expandedCount;

const COLUMNS = [
  'part_name',
  'part_number',
  'brand',
  'type',
  'compatible_vehicle',
  'category',
  'quantity',
  'minimum_stock',
  'rack_location',
  'purchase_price',
  'selling_price',
  'unit',
  'notes',
];

const rows = seedParts.map((part) => ({
  part_name: part.part_name ?? '',
  part_number: part.part_number ?? '',
  brand: part.brand ?? '',
  type: part.type ?? '',
  compatible_vehicle: part.compatible_vehicle ?? '',
  category: part.category ?? '',
  quantity: part.quantity ?? 0,
  minimum_stock: part.minimum_stock ?? 0,
  rack_location: part.rack_location ?? '',
  purchase_price: part.purchase_price ?? 0,
  selling_price: part.selling_price ?? 0,
  unit: part.unit ?? '',
  notes: part.notes ?? '',
}));

const csvOutput = Papa.unparse(rows, { columns: COLUMNS, newline: '\n' }) + '\n';
mkdirSync(path.dirname(outputPath), { recursive: true });
writeFileSync(outputPath, csvOutput, 'utf8');

console.log(`Exported ${rows.length} rows to ${path.relative(repoRoot, outputPath)}`);
console.log(`Breakdown: ${originalCount} originalParts + ${expandedCount} expanded CSV = ${rows.length} total`);
