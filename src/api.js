const DEFAULT_API_BASE_URL = import.meta.env?.PROD ? '' : 'http://127.0.0.1:8000';
const DEFAULT_TIMEOUT_MS = 15000;

export const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL ?? DEFAULT_API_BASE_URL
).replace(/\/+$/, '');

export class ApiError extends Error {
  constructor(message, { status = null, detail = null, cause = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    if (cause) this.cause = cause;
  }
}

async function requestJson(path, { method = 'GET', params = null, body: requestBody = undefined, timeoutMs = DEFAULT_TIMEOUT_MS, signal = null } = {}) {
  const baseOrigin = API_BASE_URL || (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000');
  const url = new URL(`${baseOrigin}${path}`);
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value));
      }
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onExternalAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const headers = { Accept: 'application/json' };
  const fetchOptions = { method, headers, credentials: 'include', signal: controller.signal };
  if (requestBody !== undefined) {
    headers['Content-Type'] = 'application/json';
    fetchOptions.body = JSON.stringify(requestBody);
  }

  try {
    const response = await fetch(url.toString(), fetchOptions);

    if (response.status === 204) {
      return null;
    }

    const contentType = response.headers.get('content-type') || '';
    const isJson = contentType.includes('application/json');
    const body = isJson ? await response.json().catch(() => null) : await response.text().catch(() => '');

    if (!response.ok) {
      const detail =
        body && typeof body === 'object' && 'detail' in body
          ? typeof body.detail === 'string'
            ? body.detail
            : JSON.stringify(body.detail)
          : typeof body === 'string' && body.trim()
            ? body.trim()
            : response.statusText || 'Request failed';
      throw new ApiError(`API error ${response.status}: ${detail}`, {
        status: response.status,
        detail,
      });
    }

    return body;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error?.name === 'AbortError') {
      throw new ApiError(`API request timed out after ${timeoutMs}ms (${method} ${path})`, {
        cause: error,
      });
    }
    throw new ApiError(`API network error (${method} ${path}): ${error?.message || 'Unable to reach backend'}`, {
      cause: error,
    });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', onExternalAbort);
  }
}

const VEHICLE_TYPE_RE = /Vehicle type:\s*([^.;|\n]+)/i;
const COMPAT_VEHICLE_RE = /Compatible vehicle\s*\(unverified,\s*manual mapping pending\):\s*([^.;\n]+)/i;

function parseSeedNotes(notes) {
  if (typeof notes !== 'string' || !notes.trim()) {
    return { parsedType: '', parsedVehicle: '' };
  }
  const typeMatch = notes.match(VEHICLE_TYPE_RE);
  const vehicleMatch = notes.match(COMPAT_VEHICLE_RE);
  return {
    parsedType: typeMatch ? typeMatch[1].trim() : '',
    parsedVehicle: vehicleMatch ? vehicleMatch[1].trim() : '',
  };
}

export function buildNotesWithDisplayMeta(existingNotes, type, vehicle) {
  const base = typeof existingNotes === 'string' ? existingNotes : '';
  const parts = base
    .split(/\s*\|\s*|\n+/)
    .map((segment) => segment.trim())
    .filter(
      (segment) =>
        segment &&
        !segment.match(/^Vehicle type:\s*/i) &&
        !segment.match(/^Compatible vehicle\s*\(unverified,\s*manual mapping pending\):\s*/i)
    );
  const cleanType = typeof type === 'string' ? type.trim() : '';
  const cleanVehicle = typeof vehicle === 'string' ? vehicle.trim() : '';
  if (cleanType) parts.push(`Vehicle type: ${cleanType}`);
  if (cleanVehicle) parts.push(`Compatible vehicle (unverified, manual mapping pending): ${cleanVehicle}`);
  return parts.length > 0 ? parts.join(' | ') : null;
}

const STATUS_LABEL_MAP = {
  available: 'Available',
  low_stock: 'Low Stock',
  out_of_stock: 'Out of Stock',
};

export function mapApiPartToUiPart(apiPart) {
  if (!apiPart || typeof apiPart !== 'object') {
    throw new TypeError('mapApiPartToUiPart expected an API part object');
  }

  const stock = apiPart.stock ?? {};
  const summaries = Array.isArray(apiPart.compatible_vehicle_summaries)
    ? apiPart.compatible_vehicle_summaries.filter(Boolean)
    : [];
  const vehicleIds = Array.isArray(apiPart.compatible_vehicle_ids)
    ? apiPart.compatible_vehicle_ids
    : [];
  const hasVerifiedCompat = summaries.length > 0;
  const { parsedType, parsedVehicle } = parseSeedNotes(apiPart.notes);

  const quantity = Number(stock.quantity ?? apiPart.quantity ?? 0);
  const minimum = Number(stock.minimum_stock ?? apiPart.minimum_stock ?? 0);
  const rack = stock.rack_location ?? apiPart.rack_location ?? '';
  const unit = stock.unit ?? apiPart.unit ?? 'piece';
  const rawPurchasePrice = apiPart.purchase_price;
  const purchasePrice =
    rawPurchasePrice === null || rawPurchasePrice === undefined ? null : Number(rawPurchasePrice);
  const sellingPrice = Number(apiPart.selling_price ?? 0);
  const stockStatus = apiPart.stock_status ?? (
    quantity === 0 ? 'out_of_stock' : quantity <= minimum ? 'low_stock' : 'available'
  );
  const vehicleDisplay = hasVerifiedCompat
    ? summaries.join(' / ')
    : (apiPart.compatibility_text || parsedVehicle);

  return {
    id: apiPart.id,
    name: apiPart.part_name ?? '',
    part_name: apiPart.part_name ?? '',
    number: apiPart.part_number ?? '',
    part_number: apiPart.part_number ?? '',
    brand: apiPart.brand ?? '',
    part_type: apiPart.part_type ?? '',
    type: apiPart.part_type || parsedType || 'Universal',
    vehicle_type: apiPart.part_type || parsedType || 'Universal',
    compatibility_text: apiPart.compatibility_text ?? '',
    source: apiPart.source ?? 'manual',
    source_key: apiPart.source_key ?? null,
    vehicle: vehicleDisplay,
    compatible_vehicle: vehicleDisplay,
    compatibility_verified: hasVerifiedCompat,
    compatible_vehicle_ids: vehicleIds,
    compatible_vehicle_summaries: summaries,
    category: apiPart.category_name ?? '',
    category_id: apiPart.category_id ?? null,
    supplier_id: apiPart.supplier_id ?? null,
    supplier_name: apiPart.supplier_name ?? '',
    supplierName: apiPart.supplier_name ?? '',
    supplier_part_number: apiPart.supplier_part_number ?? null,
    quantity,
    minimum,
    minimum_stock: minimum,
    unit,
    rack,
    rack_location: rack,
    purchasePrice,
    purchase_price: purchasePrice,
    sellingPrice,
    selling_price: sellingPrice,
    notes: apiPart.notes ?? '',
    is_active: apiPart.is_active ?? true,
    stock_status: stockStatus,
    status: STATUS_LABEL_MAP[stockStatus] ?? 'Available',
    created_at: apiPart.created_at ?? null,
    updated_at: apiPart.updated_at ?? null,
  };
}

export function getHealth(options) {
  return requestJson('/health', options);
}

export function getCategories(options) {
  return requestJson('/api/categories', options);
}

export function getSuppliers(options) {
  return requestJson('/api/suppliers', options);
}

export function getVehicles(options) {
  return requestJson('/api/vehicles', options);
}

export function getParts(params = {}, options = {}) {
  const {
    search,
    brand,
    part_type,
    compatibility,
    source,
    category_id,
    supplier_id,
    vehicle_id,
    status,
    limit,
    offset,
  } = params;
  return requestJson('/api/parts', {
    ...options,
    params: {
      search,
      brand,
      part_type,
      compatibility,
      source,
      category_id,
      supplier_id,
      vehicle_id,
      status,
      limit,
      offset,
    },
  });
}

export function getCatalogBrands(options) {
  return requestJson('/api/catalog/brands', options);
}

export function getCatalogCompatibilities(q = '', limit = 25, options = {}) {
  return requestJson('/api/catalog/compatibilities', {
    ...options,
    params: { q, limit },
  });
}

export function getCatalogPartNames(q = '', limit = 25, options = {}) {
  return requestJson('/api/catalog/part-names', {
    ...options,
    params: { q, limit },
  });
}

export function getInventoryReorder(options) {
  return requestJson('/api/inventory/reorder', options);
}

export function getPart(partId, options) {
  if (partId === undefined || partId === null || partId === '') {
    throw new TypeError('getPart requires a valid partId');
  }
  return requestJson(`/api/parts/${encodeURIComponent(partId)}`, options);
}

export function getInventorySummary(options) {
  return requestJson('/api/inventory/summary', options);
}

export function createPart(payload, options) {
  return requestJson('/api/parts', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updatePart(partId, payload, options) {
  if (partId === undefined || partId === null || partId === '') {
    throw new TypeError('updatePart requires a valid partId');
  }
  return requestJson(`/api/parts/${encodeURIComponent(partId)}`, {
    ...options,
    method: 'PATCH',
    body: payload,
  });
}

export function deletePart(partId, options) {
  if (partId === undefined || partId === null || partId === '') {
    throw new TypeError('deletePart requires a valid partId');
  }
  return requestJson(`/api/parts/${encodeURIComponent(partId)}`, {
    ...options,
    method: 'DELETE',
  });
}

export function createStockMovement(partId, payload, options) {
  if (partId === undefined || partId === null || partId === '') {
    throw new TypeError('createStockMovement requires a valid partId');
  }
  return requestJson(`/api/parts/${encodeURIComponent(partId)}/stock-movements`, {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function getStockMovements(partId, params = {}, options = {}) {
  if (partId === undefined || partId === null || partId === '') {
    throw new TypeError('getStockMovements requires a valid partId');
  }
  const { limit, offset } = params;
  return requestJson(`/api/parts/${encodeURIComponent(partId)}/stock-movements`, {
    ...options,
    params: { limit, offset },
  });
}

export function login(username, password, options) {
  return requestJson('/api/auth/login', {
    ...options,
    method: 'POST',
    body: { username, password },
  });
}

export function logout(options) {
  return requestJson('/api/auth/logout', {
    ...options,
    method: 'POST',
  });
}

export function getCurrentUser(options) {
  return requestJson('/api/auth/me', options);
}

export function createCategory(payload, options) {
  return requestJson('/api/categories', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updateCategory(categoryId, payload, options) {
  if (categoryId === undefined || categoryId === null || categoryId === '') {
    throw new TypeError('updateCategory requires a valid categoryId');
  }
  return requestJson(`/api/categories/${encodeURIComponent(categoryId)}`, {
    ...options,
    method: 'PATCH',
    body: payload,
  });
}

export function deleteCategory(categoryId, options) {
  if (categoryId === undefined || categoryId === null || categoryId === '') {
    throw new TypeError('deleteCategory requires a valid categoryId');
  }
  return requestJson(`/api/categories/${encodeURIComponent(categoryId)}`, {
    ...options,
    method: 'DELETE',
  });
}

export function createSupplier(payload, options) {
  return requestJson('/api/suppliers', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updateSupplier(supplierId, payload, options) {
  if (supplierId === undefined || supplierId === null || supplierId === '') {
    throw new TypeError('updateSupplier requires a valid supplierId');
  }
  return requestJson(`/api/suppliers/${encodeURIComponent(supplierId)}`, {
    ...options,
    method: 'PATCH',
    body: payload,
  });
}

export function deleteSupplier(supplierId, options) {
  if (supplierId === undefined || supplierId === null || supplierId === '') {
    throw new TypeError('deleteSupplier requires a valid supplierId');
  }
  return requestJson(`/api/suppliers/${encodeURIComponent(supplierId)}`, {
    ...options,
    method: 'DELETE',
  });
}

export function createVehicle(payload, options) {
  return requestJson('/api/vehicles', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updateVehicle(vehicleId, payload, options) {
  if (vehicleId === undefined || vehicleId === null || vehicleId === '') {
    throw new TypeError('updateVehicle requires a valid vehicleId');
  }
  return requestJson(`/api/vehicles/${encodeURIComponent(vehicleId)}`, {
    ...options,
    method: 'PATCH',
    body: payload,
  });
}

export function deleteVehicle(vehicleId, options) {
  if (vehicleId === undefined || vehicleId === null || vehicleId === '') {
    throw new TypeError('deleteVehicle requires a valid vehicleId');
  }
  return requestJson(`/api/vehicles/${encodeURIComponent(vehicleId)}`, {
    ...options,
    method: 'DELETE',
  });
}

// -- Shop Billing API (Task V4 — NO GST / NO tax fields) --

export function getShopSettings(options) {
  return requestJson('/api/shop-settings', options);
}

export function updateShopSettings(payload, options) {
  return requestJson('/api/shop-settings', {
    ...options,
    method: 'PUT',
    body: payload,
  });
}

export function createBill(payload, options) {
  return requestJson('/api/bills', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function updateBill(billId, payload, options) {
  return requestJson(`/api/bills/${encodeURIComponent(billId)}`, {
    ...options,
    method: 'PUT',
    body: payload,
  });
}

export function finalizeBill(billId, options) {
  return requestJson(`/api/bills/${encodeURIComponent(billId)}/finalize`, {
    ...options,
    method: 'POST',
  });
}

export function voidBill(billId, reason, options) {
  return requestJson(`/api/bills/${encodeURIComponent(billId)}/void`, {
    ...options,
    method: 'POST',
    body: { reason },
  });
}

export function deleteDraftBill(billId, options) {
  return requestJson(`/api/bills/${encodeURIComponent(billId)}`, {
    ...options,
    method: 'DELETE',
  });
}

export function listBills(params = {}, options = {}) {
  return requestJson('/api/bills', {
    ...options,
    params,
  });
}

export function getBill(billId, options) {
  return requestJson(`/api/bills/${encodeURIComponent(billId)}`, options);
}

export function getSalesSummary(period = 'today', options = {}) {
  return requestJson('/api/sales/summary', {
    ...options,
    params: { period },
  });
}
