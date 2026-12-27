import Papa from 'papaparse';
import expandedCatalogCsv from './expanded-catalog.csv?raw';

const originalParts = [
  { name: 'Front Brake Pad Set', number: 'HRO-SPL-BRK01', type: 'Bike', brand: 'Hero', vehicle: 'Hero Splendor Plus / HF Deluxe', category: 'Brakes', quantity: 14, minimum: 5, rack: 'A1', purchasePrice: 110, sellingPrice: 180 },
  { name: 'Rear Drum Brake Shoe', number: 'HRO-SPL-BRK02', type: 'Bike', brand: 'Hero', vehicle: 'Hero Splendor / Passion Pro', category: 'Brakes', quantity: 4, minimum: 6, rack: 'A1', purchasePrice: 95, sellingPrice: 150 },
  { name: 'Chain Sprocket Kit', number: 'HRO-SPL-CHN01', type: 'Bike', brand: 'Hero', vehicle: 'Hero Splendor Plus / iSmart', category: 'Drive Train', quantity: 6, minimum: 3, rack: 'B2', purchasePrice: 520, sellingPrice: 720 },
  { name: 'Clutch Plate Set (4 pcs)', number: 'HRO-GLM-CLT01', type: 'Bike', brand: 'Hero', vehicle: 'Hero Glamour / Super Splendor', category: 'Engine', quantity: 2, minimum: 4, rack: 'C1', purchasePrice: 280, sellingPrice: 420 },
  { name: 'Air Filter Element', number: 'HRO-HFD-FLT01', type: 'Bike', brand: 'Hero', vehicle: 'Hero HF Deluxe / Splendor', category: 'Filters', quantity: 0, minimum: 5, rack: 'D1', purchasePrice: 85, sellingPrice: 135 },
  { name: 'Accelerator Cable', number: 'HRO-PSN-CBL01', type: 'Bike', brand: 'Hero', vehicle: 'Hero Passion Pro / Glamour', category: 'Cables', quantity: 10, minimum: 4, rack: 'E2', purchasePrice: 70, sellingPrice: 120 },
  { name: 'CVT Drive Belt', number: 'HON-ACT-BLT01', type: 'Scooter', brand: 'Honda', vehicle: 'Honda Activa 6G / 5G / Dio', category: 'Drive Train', quantity: 8, minimum: 4, rack: 'B1', purchasePrice: 340, sellingPrice: 490 },
  { name: 'Variator Roller Weight Set', number: 'HON-ACT-ROL01', type: 'Scooter', brand: 'Honda', vehicle: 'Honda Activa 6G / 125', category: 'Transmission', quantity: 3, minimum: 4, rack: 'C2', purchasePrice: 140, sellingPrice: 220 },
  { name: 'Rear Brake Shoe', number: 'HON-ACT-BRK01', type: 'Scooter', brand: 'Honda', vehicle: 'Honda Activa 6G / Aviator', category: 'Brakes', quantity: 15, minimum: 6, rack: 'A2', purchasePrice: 105, sellingPrice: 165 },
  { name: 'Air Filter Foam/Paper', number: 'HON-ACT-FLT01', type: 'Scooter', brand: 'Honda', vehicle: 'Honda Activa 6G / Dio', category: 'Filters', quantity: 12, minimum: 5, rack: 'D1', purchasePrice: 115, sellingPrice: 175 },
  { name: 'Spark Plug (CPR7EA)', number: 'HON-SHN-IGN01', type: 'Bike', brand: 'Honda', vehicle: 'Honda Shine 125 / SP 125', category: 'Electrical', quantity: 20, minimum: 8, rack: 'F1', purchasePrice: 75, sellingPrice: 120 },
  { name: 'Front Fork Oil Seal', number: 'HON-UNI-SUS01', type: 'Bike', brand: 'Honda', vehicle: 'Honda Unicorn 160 / Shine', category: 'Suspension', quantity: 0, minimum: 4, rack: 'G1', purchasePrice: 90, sellingPrice: 150 },
  { name: 'Side Mirror Set (L+R)', number: 'HON-ACT-BDY01', type: 'Scooter', brand: 'Honda', vehicle: 'Honda Activa / Dio', category: 'Body', quantity: 7, minimum: 3, rack: 'H1', purchasePrice: 190, sellingPrice: 290 },
  { name: 'Drive Belt', number: 'TVS-JUP-BLT01', type: 'Scooter', brand: 'TVS', vehicle: 'TVS Jupiter 110 / 125 / Ntorq', category: 'Drive Train', quantity: 5, minimum: 4, rack: 'B1', purchasePrice: 320, sellingPrice: 460 },
  { name: 'Headlight LED Assembly', number: 'TVS-JUP-LGT01', type: 'Scooter', brand: 'TVS', vehicle: 'TVS Jupiter 125', category: 'Electrical', quantity: 2, minimum: 2, rack: 'F2', purchasePrice: 1250, sellingPrice: 1750 },
  { name: 'Clutch Cable', number: 'TVS-APR-CBL01', type: 'Bike', brand: 'TVS', vehicle: 'TVS Apache RTR 160 / 180', category: 'Cables', quantity: 9, minimum: 4, rack: 'E1', purchasePrice: 110, sellingPrice: 175 },
  { name: 'Oil Filter Cartridge', number: 'TVS-APR-FLT01', type: 'Bike', brand: 'TVS', vehicle: 'TVS Apache RTR 160 4V / 200', category: 'Filters', quantity: 11, minimum: 5, rack: 'D2', purchasePrice: 55, sellingPrice: 90 },
  { name: 'Rear Chain Sprocket Kit', number: 'TVS-X10-CHN01', type: 'Moped', brand: 'TVS', vehicle: 'TVS XL100 Heavy Duty', category: 'Drive Train', quantity: 6, minimum: 3, rack: 'B2', purchasePrice: 440, sellingPrice: 620 },
  { name: 'Front Brake Pad (Disc)', number: 'BAJ-PLS-BRK01', type: 'Bike', brand: 'Bajaj', vehicle: 'Bajaj Pulsar 150 / 180 / 220', category: 'Brakes', quantity: 10, minimum: 4, rack: 'A3', purchasePrice: 140, sellingPrice: 230 },
  { name: 'Timing Chain Kit', number: 'BAJ-PLS-ENG01', type: 'Bike', brand: 'Bajaj', vehicle: 'Bajaj Pulsar 150 / Discover', category: 'Engine', quantity: 3, minimum: 3, rack: 'C1', purchasePrice: 260, sellingPrice: 390 },
  { name: 'Carburetor Repair Kit', number: 'BAJ-PLT-FUL01', type: 'Bike', brand: 'Bajaj', vehicle: 'Bajaj Platina 100 / CT 100', category: 'Fuel System', quantity: 7, minimum: 3, rack: 'C3', purchasePrice: 130, sellingPrice: 210 },
  { name: 'Rear Shock Absorber (Pair)', number: 'BAJ-CT1-SUS01', type: 'Bike', brand: 'Bajaj', vehicle: 'Bajaj CT 100 / Platina', category: 'Suspension', quantity: 0, minimum: 2, rack: 'G2', purchasePrice: 1180, sellingPrice: 1590 },
  { name: 'Battery 12V 5Ah (MF)', number: 'BAJ-PLS-BAT01', type: 'Bike', brand: 'Bajaj', vehicle: 'Bajaj Pulsar 150 / Apache RTR', category: 'Electrical', quantity: 4, minimum: 3, rack: 'F3', purchasePrice: 920, sellingPrice: 1250 },
  { name: 'Air Filter Element', number: 'YAM-FZS-FLT01', type: 'Bike', brand: 'Yamaha', vehicle: 'Yamaha FZ-S V3 / V4', category: 'Filters', quantity: 8, minimum: 4, rack: 'D2', purchasePrice: 160, sellingPrice: 240 },
  { name: 'Front Disc Brake Pad', number: 'YAM-R15-BRK01', type: 'Bike', brand: 'Yamaha', vehicle: 'Yamaha R15 V4 / MT-15', category: 'Brakes', quantity: 5, minimum: 3, rack: 'A3', purchasePrice: 260, sellingPrice: 420 },
  { name: 'Clutch Plate Set', number: 'YAM-FZS-CLT01', type: 'Bike', brand: 'Yamaha', vehicle: 'Yamaha FZ-S / FZ-X', category: 'Engine', quantity: 2, minimum: 3, rack: 'C1', purchasePrice: 490, sellingPrice: 720 },
  { name: 'CVT Belt', number: 'YAM-RAY-BLT01', type: 'Scooter', brand: 'Yamaha', vehicle: 'Yamaha RayZR 125 / Fascino', category: 'Drive Train', quantity: 4, minimum: 4, rack: 'B1', purchasePrice: 380, sellingPrice: 540 },
  { name: 'Oil Filter Element', number: 'REN-CLS-FLT01', type: 'Bike', brand: 'Royal Enfield', vehicle: 'Royal Enfield Classic / Bullet 350', category: 'Filters', quantity: 14, minimum: 5, rack: 'D3', purchasePrice: 85, sellingPrice: 135 },
  { name: 'Front Brake Pad Set', number: 'REN-HNT-BRK01', type: 'Bike', brand: 'Royal Enfield', vehicle: 'Royal Enfield Hunter / Meteor 350', category: 'Brakes', quantity: 6, minimum: 3, rack: 'A4', purchasePrice: 290, sellingPrice: 460 },
  { name: 'Clutch Cable (Heavy Duty)', number: 'REN-CLS-CBL01', type: 'Bike', brand: 'Royal Enfield', vehicle: 'Royal Enfield Classic 350 / Standard', category: 'Cables', quantity: 3, minimum: 4, rack: 'E1', purchasePrice: 160, sellingPrice: 245 },
  { name: 'Chain Lube Spray (150 ml)', number: 'REN-UNI-LUB01', type: 'Bike', brand: 'Royal Enfield', vehicle: 'Royal Enfield Himalayan / Classic', category: 'Consumables', quantity: 10, minimum: 4, rack: 'H2', purchasePrice: 165, sellingPrice: 250 },
  { name: 'Cone Set (Steering Bearing)', number: 'REN-BLT-STR01', type: 'Bike', brand: 'Royal Enfield', vehicle: 'Royal Enfield Bullet / Classic 350', category: 'Steering', quantity: 0, minimum: 2, rack: 'G1', purchasePrice: 390, sellingPrice: 580 },
  { name: 'Brake Shoe (Rear)', number: 'SUZ-ACC-BRK01', type: 'Scooter', brand: 'Suzuki', vehicle: 'Suzuki Access 125 / Burgman', category: 'Brakes', quantity: 9, minimum: 4, rack: 'A2', purchasePrice: 110, sellingPrice: 170 },
  { name: 'Speedometer Cable', number: 'SUZ-ACC-CBL01', type: 'Scooter', brand: 'Suzuki', vehicle: 'Suzuki Access 125', category: 'Cables', quantity: 5, minimum: 3, rack: 'E2', purchasePrice: 90, sellingPrice: 145 },
  { name: 'Front Brake Pad (Disc)', number: 'SUZ-GIX-BRK01', type: 'Bike', brand: 'Suzuki', vehicle: 'Suzuki Gixxer 155 / SF', category: 'Brakes', quantity: 4, minimum: 2, rack: 'A3', purchasePrice: 190, sellingPrice: 295 },
  { name: 'Clutch Plate Assembly', number: 'BAJ-RE4-CLT01', type: 'Three-Wheeler', brand: 'Bajaj', vehicle: 'Bajaj RE Compact 4S / Maxima', category: 'Engine', quantity: 6, minimum: 3, rack: 'C4', purchasePrice: 580, sellingPrice: 820 },
  { name: 'Gear Selector Cable', number: 'BAJ-RE4-CBL01', type: 'Three-Wheeler', brand: 'Bajaj', vehicle: 'Bajaj RE Compact (CNG/Petrol)', category: 'Cables', quantity: 3, minimum: 4, rack: 'E3', purchasePrice: 210, sellingPrice: 320 },
  { name: 'Wheel Cylinder Kit', number: 'BAJ-RE4-BRK01', type: 'Three-Wheeler', brand: 'Bajaj', vehicle: 'Bajaj RE Compact / Optima', category: 'Brakes', quantity: 8, minimum: 3, rack: 'A5', purchasePrice: 160, sellingPrice: 250 },
  { name: 'Fuel Injector (CNG/Petrol)', number: 'PIA-APE-FUL01', type: 'Three-Wheeler', brand: 'Piaggio', vehicle: 'Piaggio Ape City / Auto DX', category: 'Fuel System', quantity: 1, minimum: 2, rack: 'C3', purchasePrice: 1650, sellingPrice: 2250 },
  { name: 'Diesel Fuel Filter', number: 'PIA-APE-FLT01', type: 'Three-Wheeler', brand: 'Piaggio', vehicle: 'Piaggio Ape Xtra Diesel', category: 'Filters', quantity: 10, minimum: 5, rack: 'D3', purchasePrice: 135, sellingPrice: 210 },
  { name: 'Rear Axle Shaft', number: 'TVS-KNG-AXL01', type: 'Three-Wheeler', brand: 'TVS', vehicle: 'TVS King Deluxe / Duramax', category: 'Transmission', quantity: 0, minimum: 2, rack: 'B3', purchasePrice: 1450, sellingPrice: 1980 },
  { name: 'Propeller Shaft Cross', number: 'MAH-ALF-TRN01', type: 'Three-Wheeler', brand: 'Mahindra', vehicle: 'Mahindra Alfa Load / Passenger', category: 'Transmission', quantity: 4, minimum: 2, rack: 'B3', purchasePrice: 290, sellingPrice: 430 },
  { name: '12V Horn (Universal)', number: 'UNI-ALL-ELC01', type: 'Universal', brand: 'Universal', vehicle: 'All Bikes, Scooters & Autos', category: 'Electrical', quantity: 16, minimum: 6, rack: 'F2', purchasePrice: 110, sellingPrice: 175 },
  { name: 'Engine Oil 4T 10W-30 (900 ml)', number: 'UNI-ALL-OIL01', type: 'Universal', brand: 'Universal', vehicle: 'Hero / Honda / TVS Commuters', category: 'Oil & Fluids', quantity: 24, minimum: 10, rack: 'H3', purchasePrice: 280, sellingPrice: 385 },
  { name: 'Front Brake Pad (EV)', number: 'ATH-450-BRK01', type: 'Scooter (EV)', brand: 'Ather', vehicle: 'Ather 450X / Ola S1 Pro', category: 'Brakes', quantity: 3, minimum: 3, rack: 'A4', purchasePrice: 320, sellingPrice: 495 },
];

export function getPartStatus(part) {
  if (part.quantity === 0) return 'Out of Stock';
  if (part.quantity <= part.minimum) return 'Low Stock';
  return 'Available';
}

export function formatRupees(amount) {
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(amount);
}

const brandByPrefix = { HRO: 'Hero', HON: 'Honda', BAJ: 'Bajaj', TVS: 'TVS', REN: 'Royal Enfield', UNI: 'Universal' };

function inferUnit(name) {
  if (/\b(pair|set|kit)\b/i.test(name)) return name.match(/\b(pair|set|kit)\b/i)[0].toLowerCase();
  if (/\b(oil|fluid|coolant|spray|ml|litre|l\))/i.test(name)) return 'bottle';
  return 'piece';
}

export function normalizePart(part, fallbackId = '') {
  const name = part.name ?? part.part_name ?? '';
  const number = part.number ?? part.part_number ?? '';
  const type = part.type ?? part.vehicle_type ?? 'Universal';
  const vehicle = part.vehicle ?? part.compatible_vehicle ?? '';
  const minimum = Number(part.minimum ?? part.minimum_stock ?? 0);
  const rack = part.rack ?? part.rack_location ?? '';
  const purchasePrice = Number(part.purchasePrice ?? part.purchase_price ?? 0);
  const sellingPrice = Number(part.sellingPrice ?? part.selling_price ?? 0);
  const supplierName = part.supplierName ?? part.supplier_name ?? 'Sample supplier';
  const brand = part.brand ?? brandByPrefix[number.split('-')[0]] ?? 'Universal';
  return {
    ...part,
    id: part.id ?? number ?? fallbackId,
    name,
    part_name: name,
    number,
    part_number: number,
    type,
    vehicle_type: type,
    brand,
    vehicle,
    compatible_vehicle: vehicle,
    category: part.category ?? 'Other',
    quantity: Number(part.quantity ?? 0),
    minimum,
    minimum_stock: minimum,
    rack,
    rack_location: rack,
    purchasePrice,
    purchase_price: purchasePrice,
    sellingPrice,
    selling_price: sellingPrice,
    supplierName,
    supplier_name: supplierName,
    unit: part.unit || inferUnit(name),
  };
}

const parsedExpansion = Papa.parse(expandedCatalogCsv, { header: true, dynamicTyping: true, skipEmptyLines: true });
const expandedParts = parsedExpansion.data.map((part) => ({
  ...part,
  brand: brandByPrefix[part.part_number.split('-')[0]] ?? 'Universal',
  supplier_name: 'Sample supplier',
}));
const uniqueParts = new Map();
for (const part of [...originalParts, ...expandedParts]) {
  if (!uniqueParts.has(part.number ?? part.part_number)) uniqueParts.set(part.number ?? part.part_number, part);
}

export const seedParts = [...uniqueParts.values()].map((part, index) => normalizePart(part, `sample-${index + 1}`));