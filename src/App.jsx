import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpDown, Bike, Boxes, CircleAlert, CircleCheck, CircleOff, ClipboardList, Download, Eye, EyeOff, IndianRupee, LogOut, Orbit, Pencil, Plus, RotateCcw, Search, Settings2, SlidersHorizontal, Smartphone, Trash2, UserRound, X } from 'lucide-react';
import { formatRupees, getPartStatus, normalizePart, seedParts } from './data.js';
import { buildNotesWithDisplayMeta, createCategory, createPart, createStockMovement, createSupplier, createVehicle, deleteCategory, deletePart as deleteApiPart, deleteSupplier, deleteVehicle, getCategories, getCurrentUser, getHealth, getInventorySummary, getParts, getSuppliers, getVehicles, login as loginApi, logout as logoutApi, mapApiPartToUiPart, updateCategory, updatePart, updateSupplier, updateVehicle } from './api.js';

const STORAGE_KEY = 'parts-desk.inventory.v1';
const HIDE_BUY_PRICES_KEY = 'parts-desk.hide-buy-prices';
const EMPTY_FILTERS = { type: 'All types', brand: 'All brands', category: 'All categories', status: 'All statuses' };
const ALLOW_OFFLINE_DEMO =
  !import.meta.env?.PROD ||
  String(import.meta.env?.VITE_ALLOW_OFFLINE_DEMO ?? '').toLowerCase() === 'true';

function ServerUnavailableScreen({ onRetry, retrying }) {
  return (
    <main className="login-shell">
      <section className="login-card" aria-labelledby="unavailable-title">
        <div className="login-brand">
          <div className="brand-mark"><Orbit size={21} /></div>
          <div className="brand-name">Galaxy <span>AutoParts</span><small>INVENTORY</small></div>
        </div>
        <h1 id="unavailable-title">Server unavailable</h1>
        <p className="login-copy">Unable to connect to the inventory server right now. Check your connection and try again.</p>
        <button className="button button-primary login-submit" type="button" disabled={retrying} onClick={onRetry}>
          {retrying ? 'Retrying…' : 'Retry connection'}
        </button>
      </section>
    </main>
  );
}

function readParts() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return Array.isArray(stored) ? stored.map((part, index) => normalizePart(part, `saved-${index + 1}`)) : seedParts;
  } catch { return seedParts; }
}

function SummaryCard({ title, value, note, tone, icon: Icon }) {
  return <article className={`summary-card ${tone}`}><div className="summary-top"><span>{title}</span><Icon size={18} /></div><strong>{value}</strong><small>{note}</small></article>;
}

function SnapshotInsights({ parts, summary, isLoading }) {
  const topCategories = useMemo(() => {
    const counts = new Map();
    for (const part of parts) {
      const cat = part.category || 'Uncategorized';
      counts.set(cat, (counts.get(cat) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 5);
  }, [parts]);

  const total = summary.total || 0;
  const availPct = total > 0 ? (summary.Available / total) * 100 : 0;
  const lowPct = total > 0 ? (summary['Low Stock'] / total) * 100 : 0;
  const outPct = total > 0 ? (summary['Out of Stock'] / total) * 100 : 0;
  const maxCat = topCategories[0]?.[1] || 1;

  if (isLoading || total === 0) return null;

  return (
    <section className="insights-grid" aria-label="Current inventory snapshot">
      <div className="insight-card">
        <div className="insight-head">
          <strong>Stock status distribution</strong>
          <span>Current snapshot</span>
        </div>
        <div className="status-bar-track" role="img" aria-label={`${summary.Available} available, ${summary['Low Stock']} low stock, ${summary['Out of Stock']} out of stock`}>
          {availPct > 0 && <div className="status-seg-avail" style={{ width: `${availPct}%` }} />}
          {lowPct > 0 && <div className="status-seg-low" style={{ width: `${lowPct}%` }} />}
          {outPct > 0 && <div className="status-seg-out" style={{ width: `${outPct}%` }} />}
        </div>
        <div className="status-legend">
          <span><i className="legend-dot status-seg-avail" />Available {Math.round(availPct)}%</span>
          <span><i className="legend-dot status-seg-low" />Low {Math.round(lowPct)}%</span>
          <span><i className="legend-dot status-seg-out" />Out {Math.round(outPct)}%</span>
        </div>
      </div>
      <div className="insight-card">
        <div className="insight-head">
          <strong>Top categories</strong>
          <span>Current snapshot · parts count</span>
        </div>
        <div className="cat-bars">
          {topCategories.map(([name, count]) => (
            <div className="cat-bar-row" key={name}>
              <span className="cat-bar-name" title={name}>{name}</span>
              <div className="cat-bar-track">
                <div className="cat-bar-fill" style={{ width: `${(count / maxCat) * 100}%` }} />
              </div>
              <span className="cat-bar-count">{count}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function PartActions({ part, onQuantityChange, onEdit, onDelete, stockDisabled = false, editDisabled = false, deleteDisabled = false, showDelete = true }) {
  return <div className="row-actions"><button className="quantity-action" title={stockDisabled ? 'Updating stock…' : 'Decrease quantity'} aria-label={`Decrease ${part.name} quantity`} disabled={stockDisabled || part.quantity === 0} onClick={() => onQuantityChange(part, -1)}>−</button><button className="quantity-action" title={stockDisabled ? 'Updating stock…' : 'Increase quantity'} aria-label={`Increase ${part.name} quantity`} disabled={stockDisabled} onClick={() => onQuantityChange(part, 1)}>+</button><button className="icon-button row-icon" title={editDisabled ? 'Loading…' : 'Edit part'} aria-label={`Edit ${part.name}`} disabled={editDisabled} onClick={() => onEdit(part)}><Pencil size={14} /></button>{showDelete && <button className="icon-button row-icon delete-icon" title={deleteDisabled ? 'Please wait…' : 'Delete part'} aria-label={`Delete ${part.name}`} disabled={deleteDisabled} onClick={() => onDelete(part)}><Trash2 size={14} /></button>}</div>;
}

function LoginScreen({ onLogin, noticeMessage }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (submitting) return;
    const trimmedUser = username.trim();
    if (!trimmedUser || !password) {
      setError('Enter your username and password.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await onLogin(trimmedUser, password);
    } catch (err) {
      if (err?.status === 401) {
        setError('Invalid username or password.');
      } else {
        setError(err?.message || 'Unable to sign in right now. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-shell">
      <section className="login-card" aria-labelledby="login-title">
        <div className="login-brand">
          <div className="brand-mark"><Orbit size={21} /></div>
          <div className="brand-name">Galaxy <span>AutoParts</span><small>INVENTORY</small></div>
        </div>
        <h1 id="login-title">Sign in</h1>
        <p className="login-copy">Sign in with your shop account to access inventory.</p>
        {noticeMessage && <p className="login-notice" role="status">{noticeMessage}</p>}
        <form className="login-form" onSubmit={submit} noValidate>
          <label className="field">
            Username
            <input
              autoFocus
              autoComplete="username"
              name="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              disabled={submitting}
              placeholder="Enter username"
              required
            />
          </label>
          <label className="field">
            Password
            <div className="password-field">
              <input
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                name="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={submitting}
                placeholder="Enter password"
                required
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((visible) => !visible)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                disabled={submitting}
              >
                {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button button-primary login-submit" type="submit" disabled={submitting}>
            {submitting ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </section>
    </main>
  );
}

function PartForm({ initialPart, existingParts, isApiMode = false, canEditBuyPrice = true, apiCategories = [], apiSuppliers = [], suppliersLoaded = false, apiVehicles = [], vehiclesLoaded = false, isSaving = false, onClose, onSave }) {
  const [form, setForm] = useState(
    initialPart
      ? {
          ...initialPart,
          purchasePrice: initialPart.purchasePrice ?? 0,
          supplierId: initialPart.supplier_id != null ? String(initialPart.supplier_id) : '',
          supplierPartNumber: initialPart.supplier_part_number ?? '',
        }
      : { name: '', number: '', type: 'Bike', brand: '', vehicle: '', category: '', quantity: 0, minimum: 1, rack: '', purchasePrice: 0, sellingPrice: 0, unit: 'piece', supplierName: '', supplierId: '', supplierPartNumber: '' }
  );
  const [selectedVehicleIds, setSelectedVehicleIds] = useState(() =>
    Array.isArray(initialPart?.compatible_vehicle_ids)
      ? [...new Set(initialPart.compatible_vehicle_ids.map(Number).filter(Number.isInteger))]
      : []
  );
  const [vehicleSearch, setVehicleSearch] = useState('');
  const [error, setError] = useState('');
  function update(event) {
    const { name, value } = event.target;
    setForm((current) => ({ ...current, [name]: ['quantity', 'minimum', 'purchasePrice', 'sellingPrice'].includes(name) ? Number(value) : value }));
  }
  function toggleVehicleId(rawId) {
    const id = Number(rawId);
    if (!Number.isInteger(id)) return;
    setSelectedVehicleIds((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id]
    );
  }
  async function submit(event) {
    event.preventDefault();
    if (isSaving) return;
    setError('');
    const number = form.number.trim().toUpperCase();
    if (!form.name.trim() || !number || !form.category.trim() || (!isApiMode && !form.vehicle.trim())) {
      setError(isApiMode ? 'Part name, number and category are required.' : 'Part name, number, category and compatible vehicle are required.');
      return;
    }
    if (!isApiMode && existingParts.some((part) => part.number.toUpperCase() === number && part.id !== initialPart?.id)) {
      setError('That part number is already in the inventory. Use a unique part number.');
      return;
    }
    if (isApiMode) {
      const matchedCategory = apiCategories.find((c) => c.name.trim().toLowerCase() === form.category.trim().toLowerCase());
      if (!matchedCategory) {
        setError(`Category "${form.category.trim()}" was not found in the database. Select a valid category.`);
        return;
      }
      const preserveNotesMeta = !initialPart?.compatibility_verified;
      const notes = preserveNotesMeta
        ? buildNotesWithDisplayMeta(initialPart?.notes ?? '', form.type, form.vehicle)
        : (initialPart?.notes?.trim() || null);
      const parsedSupplierId = form.supplierId ? Number(form.supplierId) : null;
      const uniqueVehicleIds = [...new Set(selectedVehicleIds.map(Number).filter(Number.isInteger))];
      const payload = {
        part_name: form.name.trim(),
        part_number: number,
        brand: form.brand.trim() || null,
        category_id: matchedCategory.id,
        supplier_id: Number.isInteger(parsedSupplierId) ? parsedSupplierId : null,
        supplier_part_number: form.supplierPartNumber.trim() || null,
        quantity: Math.max(0, Math.trunc(Number(form.quantity) || 0)),
        minimum_stock: Math.max(0, Math.trunc(Number(form.minimum) || 0)),
        unit: form.unit || 'piece',
        rack_location: form.rack.trim() || null,
        selling_price: Number(form.sellingPrice || 0).toFixed(2),
        notes,
        compatible_vehicle_ids: uniqueVehicleIds,
      };
      if (canEditBuyPrice) {
        payload.purchase_price = Number(form.purchasePrice || 0).toFixed(2);
      }
      try {
        await onSave(payload);
      } catch (err) {
        setError(formatApiErrorDetail(err, 'Could not save part to database.'));
      }
      return;
    }
    await onSave(normalizePart({ ...form, id: initialPart?.id ?? crypto.randomUUID(), name: form.name.trim(), number, vehicle: form.vehicle.trim(), category: form.category.trim(), brand: form.brand.trim() || 'Universal' }));
  }
  const categoryNames = [...new Set(apiCategories.map((c) => c.name).filter(Boolean))].sort();
  const supplierOptions = [...apiSuppliers].sort((a, b) => String(a.name).localeCompare(String(b.name)));
  const assignedMissing = isApiMode && initialPart?.supplier_id != null && !supplierOptions.some((s) => String(s.id) === String(initialPart.supplier_id));
  const vehicleOptions = [...apiVehicles].sort((a, b) => formatVehicleOptionLabel(a).localeCompare(formatVehicleOptionLabel(b)));
  const vehicleMap = new Map(vehicleOptions.map((v) => [Number(v.id), v]));
  const vehicleTerm = vehicleSearch.trim().toLowerCase();
  const filteredVehicleOptions = vehicleTerm
    ? vehicleOptions.filter((v) => {
        const text = [v.make, v.model, v.variant, v.vehicle_type, VEHICLE_TYPE_LABELS[v.vehicle_type], v.year_from, v.year_to]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        return text.includes(vehicleTerm);
      })
    : vehicleOptions;
  return <div className="modal-backdrop" onMouseDown={(event) => !isSaving && event.target === event.currentTarget && onClose()}><section className="part-modal" role="dialog" aria-modal="true" aria-labelledby="form-title">
    <div className="modal-heading"><div><span className="eyebrow">INVENTORY RECORD</span><h2 id="form-title">{initialPart ? 'Edit part' : 'Add a part'}</h2></div><button className="icon-button" type="button" disabled={isSaving} onClick={onClose} aria-label="Close form"><X size={19} /></button></div>
    <form onSubmit={submit}><div className="form-grid">
      <label className="field span-2">Part name<input autoFocus name="name" value={form.name} onChange={update} placeholder="e.g. Front brake pad set" /></label>
      <label className="field">Part number<input name="number" value={form.number} onChange={update} placeholder="e.g. HRO-SPL-BRK01" /></label>
      <label className="field">Brand<input name="brand" value={form.brand} onChange={update} placeholder="e.g. Hero" /></label>
      <label className="field">Part type<select name="type" value={form.type} onChange={update}>{['Bike', 'Scooter', 'Moped', 'Three-Wheeler', 'Universal', 'Scooter (EV)'].map((type) => <option key={type}>{type}</option>)}</select></label>
      <label className="field">Category{isApiMode ? <select name="category" value={form.category} onChange={update}><option value="">Select category…</option>{categoryNames.map((cat) => <option key={cat} value={cat}>{cat}</option>)}</select> : <input name="category" value={form.category} onChange={update} placeholder="e.g. Brakes" />}</label>
      <label className="field span-2">Compatible vehicle{isApiMode ? ' (saved as unverified note)' : ''}<input name="vehicle" value={form.vehicle} onChange={update} placeholder="e.g. Hero Splendor Plus / HF Deluxe" /></label>
      {isApiMode && (
        <div className="field span-2">
          <span>Compatible vehicles</span>
          {selectedVehicleIds.length > 0 && (
            <div className="compat-chips" aria-label="Selected compatible vehicles">
              {selectedVehicleIds.map((id) => {
                const vehicle = vehicleMap.get(id);
                const chipLabel = vehicle ? formatVehicleOptionLabel(vehicle) : `Vehicle #${id}`;
                return (
                  <span className="compat-chip" key={id}>
                    <span>{chipLabel}</span>
                    <button
                      type="button"
                      aria-label={`Remove ${chipLabel}`}
                      disabled={isSaving}
                      onClick={() => toggleVehicleId(id)}
                    >
                      <X size={12} />
                    </button>
                  </span>
                );
              })}
            </div>
          )}
          {vehiclesLoaded && vehicleOptions.length === 0 ? (
            <small className="field-hint">
              {canEditBuyPrice ? 'No vehicles yet. Add one from Manage.' : 'No vehicles yet. An owner must add vehicles first.'}
            </small>
          ) : vehicleOptions.length > 0 && (
            <div className="compat-picker">
              <input
                type="search"
                aria-label="Filter compatible vehicles"
                value={vehicleSearch}
                onChange={(event) => setVehicleSearch(event.target.value)}
                disabled={isSaving}
                placeholder="Filter vehicles by make, model or variant…"
              />
              <div className="compat-list" role="group" aria-label="Available vehicles">
                {filteredVehicleOptions.length === 0 ? (
                  <small className="compat-empty">No vehicles match your search.</small>
                ) : (
                  filteredVehicleOptions.map((vehicle) => {
                    const id = Number(vehicle.id);
                    const label = formatVehicleOptionLabel(vehicle);
                    return (
                      <label className="compat-option" key={id}>
                        <input
                          type="checkbox"
                          checked={selectedVehicleIds.includes(id)}
                          disabled={isSaving}
                          onChange={() => toggleVehicleId(id)}
                        />
                        <span>{label}</span>
                      </label>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>
      )}
      <label className="field">Unit<select name="unit" value={form.unit} onChange={update}>{['piece', 'pair', 'set', 'kit', 'bottle', 'pack', 'roll'].map((unit) => <option key={unit}>{unit}</option>)}</select></label>
      {isApiMode ? (
        <label className="field">
          Supplier
          <select name="supplierId" value={form.supplierId} onChange={update}>
            <option value="">No supplier</option>
            {assignedMissing && <option value={String(initialPart.supplier_id)}>{initialPart.supplier_name || `Supplier #${initialPart.supplier_id}`}</option>}
            {supplierOptions.map((supplier) => (
              <option key={supplier.id} value={String(supplier.id)}>
                {supplier.name}{supplier.is_active === false ? ' (inactive)' : ''}
              </option>
            ))}
          </select>
          {suppliersLoaded && supplierOptions.length === 0 && (
            <small className="field-hint">
              {canEditBuyPrice ? 'No suppliers yet. Add one from Manage.' : 'No suppliers yet. An owner must add suppliers first.'}
            </small>
          )}
        </label>
      ) : (
        <label className="field">Supplier<input name="supplierName" value={form.supplierName} onChange={update} placeholder="Optional" /></label>
      )}
      {isApiMode && (
        <label className="field span-2">
          Supplier part number
          <input name="supplierPartNumber" maxLength={100} value={form.supplierPartNumber} onChange={update} placeholder="Optional supplier reference number" />
        </label>
      )}
      <label className="field">Quantity<input type="number" min="0" step="1" name="quantity" value={form.quantity} onChange={update} /></label>
      <label className="field">Minimum stock<input type="number" min="0" step="1" name="minimum" value={form.minimum} onChange={update} /></label>
      <label className="field">Rack location<input name="rack" value={form.rack} onChange={update} placeholder="e.g. A1" /></label>
      {canEditBuyPrice
        ? <div className="field-pair"><label className="field">Buy price<input type="number" min="0" step="0.01" name="purchasePrice" value={form.purchasePrice} onChange={update} /></label><label className="field">Sell price<input type="number" min="0" step="0.01" name="sellingPrice" value={form.sellingPrice} onChange={update} /></label></div>
        : <label className="field">Sell price<input type="number" min="0" step="0.01" name="sellingPrice" value={form.sellingPrice} onChange={update} /></label>}
    </div>{error && <p className="form-error" role="alert">{error}</p>}<div className="modal-actions"><button className="button button-quiet" type="button" disabled={isSaving} onClick={onClose}>Cancel</button><button className="button button-primary" type="submit" disabled={isSaving}>{isSaving ? 'Saving…' : initialPart ? 'Save changes' : 'Add to inventory'}</button></div></form>
  </section></div>;
}

const EMPTY_SUPPLIER_FORM = {
  name: '',
  contact_person: '',
  phone: '',
  email: '',
  gstin: '',
  address: '',
  notes: '',
  is_active: true,
};

const GSTIN_RE = /^[0-9A-Z]{15}$/;

function formatApiErrorDetail(err, fallback) {
  if (err?.detail && typeof err.detail === 'string') return err.detail;
  if (err?.message) return err.message;
  return fallback;
}

function SuppliersTab({ onAuthError }) {
  const [suppliers, setSuppliers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(null);
  const [search, setSearch] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingSupplier, setEditingSupplier] = useState(null);
  const [form, setForm] = useState(EMPTY_SUPPLIER_FORM);
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  async function loadSuppliers(signal) {
    setLoading(true);
    setError('');
    try {
      const data = await getSuppliers({ signal });
      if (signal?.aborted) return;
      setSuppliers(Array.isArray(data) ? data : []);
    } catch (err) {
      if (signal?.aborted) return;
      if (onAuthError(err)) return;
      setError(formatApiErrorDetail(err, 'Failed to load suppliers.'));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    loadSuppliers(controller.signal);
    return () => controller.abort();
  }, []);

  const filteredSuppliers = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return suppliers;
    return suppliers.filter((supplier) => {
      const haystack = [
        supplier.name,
        supplier.contact_person,
        supplier.phone,
        supplier.email,
        supplier.gstin,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(term);
    });
  }, [suppliers, search]);

  function openAdd() {
    setEditingSupplier(null);
    setForm(EMPTY_SUPPLIER_FORM);
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function openEdit(supplier) {
    setEditingSupplier(supplier);
    setForm({
      name: supplier.name ?? '',
      contact_person: supplier.contact_person ?? '',
      phone: supplier.phone ?? '',
      email: supplier.email ?? '',
      gstin: supplier.gstin ?? '',
      address: supplier.address ?? '',
      notes: supplier.notes ?? '',
      is_active: supplier.is_active ?? true,
    });
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function closeForm() {
    if (saving) return;
    setFormOpen(false);
    setEditingSupplier(null);
    setForm(EMPTY_SUPPLIER_FORM);
    setFormError('');
  }

  function updateField(event) {
    const { name, type, value, checked } = event.target;
    setForm((current) => ({
      ...current,
      [name]: type === 'checkbox' ? checked : value,
    }));
  }

  async function submitForm(event) {
    event.preventDefault();
    if (saving) return;
    setFormError('');

    const trimmedName = form.name.trim();
    if (!trimmedName) {
      setFormError('Supplier name is required.');
      return;
    }

    const normalizedGstin = form.gstin.trim().toUpperCase();
    if (normalizedGstin && !GSTIN_RE.test(normalizedGstin)) {
      setFormError('GSTIN must be exactly 15 uppercase letters or digits.');
      return;
    }

    const payload = {
      name: trimmedName,
      contact_person: form.contact_person.trim() || null,
      phone: form.phone.trim() || null,
      email: form.email.trim() || null,
      gstin: normalizedGstin || null,
      address: form.address.trim() || null,
      notes: form.notes.trim() || null,
      is_active: Boolean(form.is_active),
    };

    setSaving(true);
    try {
      if (editingSupplier) {
        await updateSupplier(editingSupplier.id, payload);
        setNotice({ tone: 'success', text: `Updated supplier "${trimmedName}".` });
      } else {
        await createSupplier(payload);
        setNotice({ tone: 'success', text: `Added supplier "${trimmedName}".` });
      }
      setFormOpen(false);
      setEditingSupplier(null);
      setForm(EMPTY_SUPPLIER_FORM);
      await loadSuppliers();
    } catch (err) {
      if (onAuthError(err)) return;
      setFormError(formatApiErrorDetail(err, 'Could not save supplier.'));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(supplier) {
    if (deletingId !== null || saving) return;
    if (!window.confirm(`Delete supplier "${supplier.name}"?`)) return;
    setDeletingId(supplier.id);
    setNotice(null);
    try {
      await deleteSupplier(supplier.id);
      setNotice({ tone: 'success', text: `Deleted supplier "${supplier.name}".` });
      if (editingSupplier?.id === supplier.id) {
        closeForm();
      }
      await loadSuppliers();
    } catch (err) {
      if (onAuthError(err)) return;
      setNotice({
        tone: 'error',
        text: formatApiErrorDetail(err, `Could not delete supplier "${supplier.name}".`),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="manage-panel" role="tabpanel" aria-label="Suppliers">
      {notice && (
        <div className={`feedback-notice manage-feedback feedback-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}>
          <span>{notice.text}</span>
          <button type="button" className="notice-dismiss" aria-label="Dismiss notice" onClick={() => setNotice(null)}>
            <X size={14} />
          </button>
        </div>
      )}

      <div className="manage-toolbar">
        <label className="search-box manage-search">
          <Search size={15} />
          <input
            aria-label="Search suppliers"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search name, contact, phone, email or GSTIN"
          />
        </label>
        <button className="button button-primary" type="button" onClick={openAdd} disabled={saving}>
          <Plus size={15} /> Add supplier
        </button>
      </div>

      {formOpen && (
        <form className="manage-form-card" onSubmit={submitForm} noValidate>
          <div className="manage-form-head">
            <h3>{editingSupplier ? `Edit supplier` : 'Add supplier'}</h3>
            <button className="icon-button" type="button" disabled={saving} onClick={closeForm} aria-label="Close supplier form">
              <X size={16} />
            </button>
          </div>
          <div className="form-grid">
            <label className="field span-2">
              Name *
              <input
                autoFocus
                name="name"
                maxLength={100}
                value={form.name}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. Sri Lakshmi Auto Distributors"
                required
              />
            </label>
            <label className="field">
              Contact person
              <input
                name="contact_person"
                maxLength={100}
                value={form.contact_person}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
            <label className="field">
              Phone
              <input
                name="phone"
                maxLength={32}
                value={form.phone}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
            <label className="field">
              Email
              <input
                type="email"
                name="email"
                maxLength={254}
                value={form.email}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
            <label className="field">
              GSTIN (15 characters)
              <input
                name="gstin"
                maxLength={15}
                value={form.gstin}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. 36ABCDE1234F1Z5"
              />
            </label>
            <label className="field span-2">
              Address
              <input
                name="address"
                maxLength={500}
                value={form.address}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
            <label className="field span-2">
              Notes
              <input
                name="notes"
                maxLength={500}
                value={form.notes}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
            <label className="checkbox-field span-2">
              <input
                type="checkbox"
                name="is_active"
                checked={form.is_active}
                onChange={updateField}
                disabled={saving}
              />
              <span>Active supplier</span>
            </label>
          </div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className="modal-actions manage-form-actions">
            <button className="button button-quiet" type="button" disabled={saving} onClick={closeForm}>
              Cancel
            </button>
            <button className="button button-primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : editingSupplier ? 'Save supplier' : 'Create supplier'}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="manage-state">
          <strong>Loading suppliers…</strong>
          <span>Fetching records from database.</span>
        </div>
      ) : error ? (
        <div className="manage-state manage-state-error" role="alert">
          <strong>Could not load suppliers</strong>
          <span>{error}</span>
          <button className="button button-outline" type="button" onClick={() => loadSuppliers()}>
            Retry
          </button>
        </div>
      ) : suppliers.length === 0 ? (
        <div className="manage-state">
          <strong>No suppliers yet.</strong>
          <span>Use Add supplier to create your first supplier record.</span>
        </div>
      ) : filteredSuppliers.length === 0 ? (
        <div className="manage-state">
          <strong>No matching suppliers</strong>
          <span>Try a different search term.</span>
        </div>
      ) : (
        <div className="manage-list">
          {filteredSuppliers.map((supplier) => {
            const details = [
              supplier.contact_person && `Contact: ${supplier.contact_person}`,
              supplier.phone && `Phone: ${supplier.phone}`,
              supplier.email && `Email: ${supplier.email}`,
              supplier.gstin && `GSTIN: ${supplier.gstin}`,
              supplier.address && `Address: ${supplier.address}`,
              supplier.notes && `Notes: ${supplier.notes}`,
            ].filter(Boolean);
            const busy = deletingId === supplier.id || saving;
            return (
              <article className="manage-card" key={supplier.id}>
                <div className="manage-card-main">
                  <div className="manage-card-head">
                    <strong>{supplier.name}</strong>
                    <span className={`status-pill ${supplier.is_active ? 'status-available' : 'status-inactive'}`}>
                      {supplier.is_active ? 'Active' : 'Inactive'}
                    </span>
                  </div>
                  {details.length > 0 && (
                    <div className="manage-card-meta">
                      {details.map((line) => (
                        <span key={line}>{line}</span>
                      ))}
                    </div>
                  )}
                </div>
                <div className="manage-card-actions">
                  <button
                    className="icon-button row-icon"
                    type="button"
                    title="Edit supplier"
                    aria-label={`Edit ${supplier.name}`}
                    disabled={busy}
                    onClick={() => openEdit(supplier)}
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    className="icon-button row-icon delete-icon"
                    type="button"
                    title={deletingId === supplier.id ? 'Deleting…' : 'Delete supplier'}
                    aria-label={`Delete ${supplier.name}`}
                    disabled={busy}
                    onClick={() => handleDelete(supplier)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

const VEHICLE_TYPE_OPTIONS = [
  { value: 'bike', label: 'Bike' },
  { value: 'scooter', label: 'Scooter' },
  { value: 'moped', label: 'Moped' },
  { value: 'three_wheeler', label: 'Three-Wheeler' },
  { value: 'other', label: 'Other' },
];

const VEHICLE_TYPE_LABELS = Object.fromEntries(VEHICLE_TYPE_OPTIONS.map((opt) => [opt.value, opt.label]));

const FUEL_TYPE_OPTIONS = [
  { value: 'petrol', label: 'Petrol' },
  { value: 'diesel', label: 'Diesel' },
  { value: 'cng', label: 'CNG' },
  { value: 'electric', label: 'Electric' },
  { value: 'other', label: 'Other' },
];

const FUEL_TYPE_LABELS = Object.fromEntries(FUEL_TYPE_OPTIONS.map((opt) => [opt.value, opt.label]));

const EMPTY_VEHICLE_FORM = {
  make: '',
  model: '',
  variant: '',
  vehicle_type: 'bike',
  fuel_type: '',
  year_from: '',
  year_to: '',
  notes: '',
};

const VEHICLE_YEAR_MIN = 1886;
const VEHICLE_YEAR_MAX = 2200;

function formatVehicleTitle(vehicle) {
  return [vehicle.make, vehicle.model, vehicle.variant].filter(Boolean).join(' ');
}

function formatVehicleYears(vehicle) {
  if (vehicle.year_from != null && vehicle.year_to != null) {
    return vehicle.year_from === vehicle.year_to ? String(vehicle.year_from) : `${vehicle.year_from}–${vehicle.year_to}`;
  }
  if (vehicle.year_from != null) return `${vehicle.year_from}–`;
  if (vehicle.year_to != null) return `–${vehicle.year_to}`;
  return '';
}

function formatVehicleOptionLabel(vehicle) {
  const title = formatVehicleTitle(vehicle);
  const years = formatVehicleYears(vehicle);
  return years ? `${title} (${years})` : title;
}

function formatCompatibleVehiclesSummary(part, vehicleMap) {
  const ids = Array.isArray(part.compatible_vehicle_ids) ? part.compatible_vehicle_ids.map(Number).filter(Number.isInteger) : [];
  if (ids.length === 0) {
    return { text: part.vehicle, title: part.vehicle, searchText: '' };
  }
  const fullLabels = ids.map((id) => {
    const vehicle = vehicleMap?.get(id);
    if (vehicle) return formatVehicleOptionLabel(vehicle);
    return null;
  }).filter(Boolean);
  const fallbackSummaries = Array.isArray(part.compatible_vehicle_summaries) ? part.compatible_vehicle_summaries.filter(Boolean) : [];
  const labels = fullLabels.length > 0 ? fullLabels : fallbackSummaries;
  if (labels.length === 0) {
    return { text: part.vehicle, title: part.vehicle, searchText: '' };
  }
  const searchText = ids.map((id) => {
    const v = vehicleMap?.get(id);
    return v ? [v.make, v.model, v.variant].filter(Boolean).join(' ') : '';
  }).concat(fallbackSummaries).filter(Boolean).join(' ');
  const title = labels.join(' / ');
  const text = labels.length > 2 ? `${labels.slice(0, 2).join(' / ')} +${labels.length - 2} more` : title;
  return { text, title, searchText };
}

function parseOptionalYear(raw) {
  const trimmed = String(raw ?? '').trim();
  if (!trimmed) return { value: null, valid: true };
  if (!/^\d{4}$/.test(trimmed)) return { value: null, valid: false };
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < VEHICLE_YEAR_MIN || num > VEHICLE_YEAR_MAX) {
    return { value: null, valid: false };
  }
  return { value: num, valid: true };
}

function VehiclesTab({ onAuthError }) {
  const [vehicles, setVehicles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(null);
  const [search, setSearch] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingVehicle, setEditingVehicle] = useState(null);
  const [form, setForm] = useState(EMPTY_VEHICLE_FORM);
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  async function loadVehicles(signal) {
    setLoading(true);
    setError('');
    try {
      const data = await getVehicles({ signal });
      if (signal?.aborted) return;
      setVehicles(Array.isArray(data) ? data : []);
    } catch (err) {
      if (signal?.aborted) return;
      if (onAuthError(err)) return;
      setError(formatApiErrorDetail(err, 'Failed to load vehicles.'));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    loadVehicles(controller.signal);
    return () => controller.abort();
  }, []);

  const filteredVehicles = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return vehicles;
    return vehicles.filter((vehicle) => {
      const haystack = [
        vehicle.make,
        vehicle.model,
        vehicle.variant,
        vehicle.vehicle_type,
        VEHICLE_TYPE_LABELS[vehicle.vehicle_type],
        vehicle.fuel_type,
        FUEL_TYPE_LABELS[vehicle.fuel_type],
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(term);
    });
  }, [vehicles, search]);

  function openAdd() {
    setEditingVehicle(null);
    setForm(EMPTY_VEHICLE_FORM);
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function openEdit(vehicle) {
    setEditingVehicle(vehicle);
    setForm({
      make: vehicle.make ?? '',
      model: vehicle.model ?? '',
      variant: vehicle.variant ?? '',
      vehicle_type: vehicle.vehicle_type ?? 'bike',
      fuel_type: vehicle.fuel_type ?? '',
      year_from: vehicle.year_from != null ? String(vehicle.year_from) : '',
      year_to: vehicle.year_to != null ? String(vehicle.year_to) : '',
      notes: vehicle.notes ?? '',
    });
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function closeForm() {
    if (saving) return;
    setFormOpen(false);
    setEditingVehicle(null);
    setForm(EMPTY_VEHICLE_FORM);
    setFormError('');
  }

  function updateField(event) {
    const { name, value } = event.target;
    setForm((current) => ({ ...current, [name]: value }));
  }

  async function submitForm(event) {
    event.preventDefault();
    if (saving) return;
    setFormError('');

    const trimmedMake = form.make.trim();
    const trimmedModel = form.model.trim();
    if (!trimmedMake || !trimmedModel) {
      setFormError('Make and model are required.');
      return;
    }

    const vehicleType = String(form.vehicle_type ?? '').trim().toLowerCase();
    if (!VEHICLE_TYPE_LABELS[vehicleType]) {
      setFormError('Select a valid vehicle type.');
      return;
    }

    const fuelType = String(form.fuel_type ?? '').trim().toLowerCase();
    if (fuelType && !FUEL_TYPE_LABELS[fuelType]) {
      setFormError('Select a valid fuel type.');
      return;
    }

    const parsedFrom = parseOptionalYear(form.year_from);
    if (!parsedFrom.valid) {
      setFormError(`Year from must be a whole year between ${VEHICLE_YEAR_MIN} and ${VEHICLE_YEAR_MAX}.`);
      return;
    }

    const parsedTo = parseOptionalYear(form.year_to);
    if (!parsedTo.valid) {
      setFormError(`Year to must be a whole year between ${VEHICLE_YEAR_MIN} and ${VEHICLE_YEAR_MAX}.`);
      return;
    }

    if (parsedFrom.value !== null && parsedTo.value !== null && parsedFrom.value > parsedTo.value) {
      setFormError('Year from must not be greater than year to.');
      return;
    }

    const payload = {
      make: trimmedMake,
      model: trimmedModel,
      variant: form.variant.trim() || null,
      vehicle_type: vehicleType,
      fuel_type: fuelType || null,
      year_from: parsedFrom.value,
      year_to: parsedTo.value,
      notes: form.notes.trim() || null,
    };

    const label = [trimmedMake, trimmedModel, payload.variant].filter(Boolean).join(' ');
    setSaving(true);
    try {
      if (editingVehicle) {
        await updateVehicle(editingVehicle.id, payload);
        setNotice({ tone: 'success', text: `Updated vehicle "${label}".` });
      } else {
        await createVehicle(payload);
        setNotice({ tone: 'success', text: `Added vehicle "${label}".` });
      }
      setFormOpen(false);
      setEditingVehicle(null);
      setForm(EMPTY_VEHICLE_FORM);
      await loadVehicles();
    } catch (err) {
      if (onAuthError(err)) return;
      setFormError(formatApiErrorDetail(err, 'Could not save vehicle.'));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(vehicle) {
    if (deletingId !== null || saving) return;
    const label = formatVehicleTitle(vehicle);
    if (!window.confirm(`Delete vehicle "${label}"?`)) return;
    setDeletingId(vehicle.id);
    setNotice(null);
    try {
      await deleteVehicle(vehicle.id);
      setNotice({ tone: 'success', text: `Deleted vehicle "${label}".` });
      if (editingVehicle?.id === vehicle.id) {
        closeForm();
      }
      await loadVehicles();
    } catch (err) {
      if (onAuthError(err)) return;
      setNotice({
        tone: 'error',
        text: formatApiErrorDetail(err, `Could not delete vehicle "${label}".`),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="manage-panel" role="tabpanel" aria-label="Vehicles">
      {notice && (
        <div className={`feedback-notice manage-feedback feedback-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}>
          <span>{notice.text}</span>
          <button type="button" className="notice-dismiss" aria-label="Dismiss notice" onClick={() => setNotice(null)}>
            <X size={14} />
          </button>
        </div>
      )}

      <div className="manage-toolbar">
        <label className="search-box manage-search">
          <Search size={15} />
          <input
            aria-label="Search vehicles"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search make, model, variant, type or fuel"
          />
        </label>
        <button className="button button-primary" type="button" onClick={openAdd} disabled={saving}>
          <Plus size={15} /> Add vehicle
        </button>
      </div>

      {formOpen && (
        <form className="manage-form-card" onSubmit={submitForm} noValidate>
          <div className="manage-form-head">
            <h3>{editingVehicle ? 'Edit vehicle' : 'Add vehicle'}</h3>
            <button className="icon-button" type="button" disabled={saving} onClick={closeForm} aria-label="Close vehicle form">
              <X size={16} />
            </button>
          </div>
          <div className="form-grid">
            <label className="field">
              Make *
              <input
                autoFocus
                name="make"
                maxLength={100}
                value={form.make}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. Honda"
                required
              />
            </label>
            <label className="field">
              Model *
              <input
                name="model"
                maxLength={100}
                value={form.model}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. Activa"
                required
              />
            </label>
            <label className="field">
              Variant
              <input
                name="variant"
                maxLength={50}
                value={form.variant}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. 6G"
              />
            </label>
            <label className="field">
              Vehicle type *
              <select name="vehicle_type" value={form.vehicle_type} onChange={updateField} disabled={saving} required>
                {VEHICLE_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
            <label className="field">
              Fuel type
              <select name="fuel_type" value={form.fuel_type} onChange={updateField} disabled={saving}>
                <option value="">Not specified</option>
                {FUEL_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
            <div className="field-pair">
              <label className="field">
                Year from
                <input
                  type="number"
                  min={VEHICLE_YEAR_MIN}
                  max={VEHICLE_YEAR_MAX}
                  step="1"
                  name="year_from"
                  value={form.year_from}
                  onChange={updateField}
                  disabled={saving}
                  placeholder="e.g. 2018"
                />
              </label>
              <label className="field">
                Year to
                <input
                  type="number"
                  min={VEHICLE_YEAR_MIN}
                  max={VEHICLE_YEAR_MAX}
                  step="1"
                  name="year_to"
                  value={form.year_to}
                  onChange={updateField}
                  disabled={saving}
                  placeholder="e.g. 2024"
                />
              </label>
            </div>
            <label className="field span-2">
              Notes
              <input
                name="notes"
                maxLength={500}
                value={form.notes}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
          </div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className="modal-actions manage-form-actions">
            <button className="button button-quiet" type="button" disabled={saving} onClick={closeForm}>
              Cancel
            </button>
            <button className="button button-primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : editingVehicle ? 'Save vehicle' : 'Create vehicle'}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="manage-state">
          <strong>Loading vehicles…</strong>
          <span>Fetching records from database.</span>
        </div>
      ) : error ? (
        <div className="manage-state manage-state-error" role="alert">
          <strong>Could not load vehicles</strong>
          <span>{error}</span>
          <button className="button button-outline" type="button" onClick={() => loadVehicles()}>
            Retry
          </button>
        </div>
      ) : vehicles.length === 0 ? (
        <div className="manage-state">
          <strong>No vehicles yet.</strong>
          <span>Use Add vehicle to create your first vehicle record.</span>
        </div>
      ) : filteredVehicles.length === 0 ? (
        <div className="manage-state">
          <strong>No matching vehicles</strong>
          <span>Try a different search term.</span>
        </div>
      ) : (
        <div className="manage-list">
          {filteredVehicles.map((vehicle) => {
            const label = formatVehicleTitle(vehicle);
            const years = formatVehicleYears(vehicle);
            const details = [
              vehicle.variant && `Variant: ${vehicle.variant}`,
              vehicle.fuel_type && `Fuel: ${FUEL_TYPE_LABELS[vehicle.fuel_type] ?? vehicle.fuel_type}`,
              years && `Years: ${years}`,
              vehicle.notes && `Notes: ${vehicle.notes}`,
            ].filter(Boolean);
            const busy = deletingId === vehicle.id || saving;
            return (
              <article className="manage-card" key={vehicle.id}>
                <div className="manage-card-main">
                  <div className="manage-card-head">
                    <strong>{vehicle.make} {vehicle.model}</strong>
                    <span className="status-pill status-available">
                      {VEHICLE_TYPE_LABELS[vehicle.vehicle_type] ?? vehicle.vehicle_type}
                    </span>
                  </div>
                  {details.length > 0 && (
                    <div className="manage-card-meta">
                      {details.map((line) => (
                        <span key={line}>{line}</span>
                      ))}
                    </div>
                  )}
                </div>
                <div className="manage-card-actions">
                  <button
                    className="icon-button row-icon"
                    type="button"
                    title="Edit vehicle"
                    aria-label={`Edit ${label}`}
                    disabled={busy}
                    onClick={() => openEdit(vehicle)}
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    className="icon-button row-icon delete-icon"
                    type="button"
                    title={deletingId === vehicle.id ? 'Deleting…' : 'Delete vehicle'}
                    aria-label={`Delete ${label}`}
                    disabled={busy}
                    onClick={() => handleDelete(vehicle)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

const EMPTY_CATEGORY_FORM = {
  name: '',
  description: '',
};

function CategoriesTab({ onAuthError, onCategoriesChanged }) {
  const [categories, setCategories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(null);
  const [search, setSearch] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingCategory, setEditingCategory] = useState(null);
  const [form, setForm] = useState(EMPTY_CATEGORY_FORM);
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  async function loadCategories(signal) {
    setLoading(true);
    setError('');
    try {
      const data = await getCategories({ signal });
      if (signal?.aborted) return;
      const list = Array.isArray(data) ? data : [];
      setCategories(list);
      if (onCategoriesChanged) onCategoriesChanged(list);
    } catch (err) {
      if (signal?.aborted) return;
      if (onAuthError(err)) return;
      setError(formatApiErrorDetail(err, 'Failed to load categories.'));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    loadCategories(controller.signal);
    return () => controller.abort();
  }, []);

  const filteredCategories = useMemo(() => {
    const sorted = [...categories].sort((a, b) => String(a.name).localeCompare(String(b.name)));
    const term = search.trim().toLowerCase();
    if (!term) return sorted;
    return sorted.filter((cat) =>
      [cat.name, cat.description].filter(Boolean).join(' ').toLowerCase().includes(term)
    );
  }, [categories, search]);

  function openAdd() {
    setEditingCategory(null);
    setForm(EMPTY_CATEGORY_FORM);
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function openEdit(category) {
    setEditingCategory(category);
    setForm({
      name: category.name ?? '',
      description: category.description ?? '',
    });
    setFormError('');
    setNotice(null);
    setFormOpen(true);
  }

  function closeForm() {
    if (saving) return;
    setFormOpen(false);
    setEditingCategory(null);
    setForm(EMPTY_CATEGORY_FORM);
    setFormError('');
  }

  function updateField(event) {
    const { name, value } = event.target;
    setForm((current) => ({ ...current, [name]: value }));
  }

  async function submitForm(event) {
    event.preventDefault();
    if (saving) return;
    setFormError('');

    const trimmedName = form.name.trim();
    if (!trimmedName) {
      setFormError('Category name is required.');
      return;
    }

    const payload = {
      name: trimmedName,
      description: form.description.trim() || null,
    };

    setSaving(true);
    try {
      if (editingCategory) {
        await updateCategory(editingCategory.id, payload);
        setNotice({ tone: 'success', text: `Updated category "${trimmedName}".` });
      } else {
        await createCategory(payload);
        setNotice({ tone: 'success', text: `Added category "${trimmedName}".` });
      }
      setFormOpen(false);
      setEditingCategory(null);
      setForm(EMPTY_CATEGORY_FORM);
      await loadCategories();
    } catch (err) {
      if (onAuthError(err)) return;
      setFormError(formatApiErrorDetail(err, 'Could not save category.'));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(category) {
    if (deletingId !== null || saving) return;
    if (!window.confirm(`Delete category "${category.name}"?`)) return;
    setDeletingId(category.id);
    setNotice(null);
    try {
      await deleteCategory(category.id);
      setNotice({ tone: 'success', text: `Deleted category "${category.name}".` });
      if (editingCategory?.id === category.id) {
        closeForm();
      }
      await loadCategories();
    } catch (err) {
      if (onAuthError(err)) return;
      setNotice({
        tone: 'error',
        text: formatApiErrorDetail(err, `Could not delete category "${category.name}".`),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="manage-panel" role="tabpanel" aria-label="Categories">
      {notice && (
        <div className={`feedback-notice manage-feedback feedback-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}>
          <span>{notice.text}</span>
          <button type="button" className="notice-dismiss" aria-label="Dismiss notice" onClick={() => setNotice(null)}>
            <X size={14} />
          </button>
        </div>
      )}

      <div className="manage-toolbar">
        <label className="search-box manage-search">
          <Search size={15} />
          <input
            aria-label="Search categories"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search category name or description"
          />
        </label>
        <button className="button button-primary" type="button" onClick={openAdd} disabled={saving}>
          <Plus size={15} /> Add category
        </button>
      </div>

      {formOpen && (
        <form className="manage-form-card" onSubmit={submitForm} noValidate>
          <div className="manage-form-head">
            <h3>{editingCategory ? 'Edit category' : 'Add category'}</h3>
            <button className="icon-button" type="button" disabled={saving} onClick={closeForm} aria-label="Close category form">
              <X size={16} />
            </button>
          </div>
          <div className="form-grid">
            <label className="field span-2">
              Name *
              <input
                autoFocus
                name="name"
                maxLength={100}
                value={form.name}
                onChange={updateField}
                disabled={saving}
                placeholder="e.g. Suspension"
                required
              />
            </label>
            <label className="field span-2">
              Description
              <input
                name="description"
                maxLength={500}
                value={form.description}
                onChange={updateField}
                disabled={saving}
                placeholder="Optional"
              />
            </label>
          </div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className="modal-actions manage-form-actions">
            <button className="button button-quiet" type="button" disabled={saving} onClick={closeForm}>
              Cancel
            </button>
            <button className="button button-primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : editingCategory ? 'Save category' : 'Create category'}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="manage-state">
          <strong>Loading categories…</strong>
          <span>Fetching records from database.</span>
        </div>
      ) : error ? (
        <div className="manage-state manage-state-error" role="alert">
          <strong>Could not load categories</strong>
          <span>{error}</span>
          <button className="button button-outline" type="button" onClick={() => loadCategories()}>
            Retry
          </button>
        </div>
      ) : categories.length === 0 ? (
        <div className="manage-state">
          <strong>No categories yet.</strong>
          <span>Use Add category to create your first category.</span>
        </div>
      ) : filteredCategories.length === 0 ? (
        <div className="manage-state">
          <strong>No matching categories</strong>
          <span>Try a different search term.</span>
        </div>
      ) : (
        <div className="manage-list">
          {filteredCategories.map((category) => {
            const busy = deletingId === category.id || saving;
            return (
              <article className="manage-card" key={category.id}>
                <div className="manage-card-main">
                  <div className="manage-card-head">
                    <strong>{category.name}</strong>
                  </div>
                  {category.description && (
                    <div className="manage-card-meta">
                      <span>{category.description}</span>
                    </div>
                  )}
                </div>
                <div className="manage-card-actions">
                  <button
                    className="icon-button row-icon"
                    type="button"
                    title="Edit category"
                    aria-label={`Edit ${category.name}`}
                    disabled={busy}
                    onClick={() => openEdit(category)}
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    className="icon-button row-icon delete-icon"
                    type="button"
                    title={deletingId === category.id ? 'Deleting…' : 'Delete category'}
                    aria-label={`Delete ${category.name}`}
                    disabled={busy}
                    onClick={() => handleDelete(category)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ManageModal({ onClose, onAuthError, onCategoriesChanged }) {
  const [activeTab, setActiveTab] = useState('suppliers');
  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="part-modal manage-modal" role="dialog" aria-modal="true" aria-labelledby="manage-title">
        <div className="modal-heading">
          <div>
            <span className="eyebrow">MASTER DATA</span>
            <h2 id="manage-title">Manage master data</h2>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="Close manage modal">
            <X size={19} />
          </button>
        </div>
        <div className="manage-tabs" role="tablist" aria-label="Master data sections">
          <button
            className={`manage-tab${activeTab === 'suppliers' ? ' active' : ''}`}
            type="button"
            role="tab"
            aria-selected={activeTab === 'suppliers'}
            onClick={() => setActiveTab('suppliers')}
          >
            Suppliers
          </button>
          <button
            className={`manage-tab${activeTab === 'vehicles' ? ' active' : ''}`}
            type="button"
            role="tab"
            aria-selected={activeTab === 'vehicles'}
            onClick={() => setActiveTab('vehicles')}
          >
            Vehicles
          </button>
          <button
            className={`manage-tab${activeTab === 'categories' ? ' active' : ''}`}
            type="button"
            role="tab"
            aria-selected={activeTab === 'categories'}
            onClick={() => setActiveTab('categories')}
          >
            Categories
          </button>
        </div>
        {activeTab === 'suppliers'
          ? <SuppliersTab onAuthError={onAuthError} />
          : activeTab === 'vehicles'
            ? <VehiclesTab onAuthError={onAuthError} />
            : <CategoriesTab onAuthError={onAuthError} onCategoriesChanged={onCategoriesChanged} />}
        <div className="modal-actions">
          <button className="button button-outline" type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </section>
    </div>
  );
}

function escapeCsvCell(value) {
  const str = value === null || value === undefined ? '' : String(value);
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function getLocalDateIso() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function computeReorderRow(part) {
  const quantity = Number(part.quantity ?? 0);
  const minimum = Number(part.minimum ?? 0);
  const status = quantity === 0 ? 'Out of Stock' : 'Low Stock';
  const suggestedOrderQty = Math.max(minimum * 2 - quantity, minimum);
  const buyPrice = Number(part.purchasePrice ?? 0);
  const estimatedLineCost = Math.round(suggestedOrderQty * buyPrice * 100) / 100;
  return {
    part,
    quantity,
    minimum,
    status,
    suggestedOrderQty,
    buyPrice,
    estimatedLineCost,
    supplierDisplay: part.supplier_name || 'No supplier',
  };
}

function ReorderModal({ parts, onClose, onRefresh }) {
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const reorderRows = useMemo(() => {
    const rows = parts
      .filter((part) => part.is_active !== false && Number(part.quantity ?? 0) <= Number(part.minimum ?? 0))
      .map(computeReorderRow);
    rows.sort((a, b) => {
      if (a.status !== b.status) {
        return a.status === 'Out of Stock' ? -1 : 1;
      }
      const aHasSup = Boolean(a.part.supplier_name);
      const bHasSup = Boolean(b.part.supplier_name);
      if (aHasSup !== bHasSup) return aHasSup ? -1 : 1;
      const supCmp = a.supplierDisplay.localeCompare(b.supplierDisplay);
      if (supCmp !== 0) return supCmp;
      const nameCmp = String(a.part.name).localeCompare(String(b.part.name));
      if (nameCmp !== 0) return nameCmp;
      return String(a.part.number).localeCompare(String(b.part.number));
    });
    return rows;
  }, [parts]);

  const totals = useMemo(() => {
    let outOfStock = 0;
    let lowStock = 0;
    let totalCost = 0;
    for (const row of reorderRows) {
      if (row.status === 'Out of Stock') outOfStock += 1;
      else lowStock += 1;
      totalCost += row.estimatedLineCost;
    }
    return {
      count: reorderRows.length,
      outOfStock,
      lowStock,
      totalCost: Math.round(totalCost * 100) / 100,
    };
  }, [reorderRows]);

  const filteredRows = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return reorderRows;
    return reorderRows.filter((row) =>
      [row.part.name, row.part.number, row.part.category, row.supplierDisplay, row.part.supplier_part_number]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(term)
    );
  }, [reorderRows, search]);

  const filteredSubtotal = useMemo(() => {
    let sum = 0;
    for (const row of filteredRows) sum += row.estimatedLineCost;
    return Math.round(sum * 100) / 100;
  }, [filteredRows]);

  const isFiltered = search.trim() !== '';

  async function handleRefresh() {
    if (refreshing) return;
    setRefreshing(true);
    setError('');
    try {
      await onRefresh();
    } catch (err) {
      setError(formatApiErrorDetail(err, 'Could not refresh reorder list.'));
    } finally {
      setRefreshing(false);
    }
  }

  function downloadCsv() {
    if (filteredRows.length === 0) return;
    const headers = [
      'part_name',
      'part_number',
      'category',
      'supplier',
      'supplier_part_number',
      'rack_location',
      'quantity',
      'minimum_stock',
      'suggested_order_quantity',
      'purchase_price',
      'estimated_line_cost',
      'status',
    ];
    const lines = [headers.join(',')];
    for (const row of filteredRows) {
      lines.push(
        [
          row.part.name,
          row.part.number,
          row.part.category,
          row.supplierDisplay,
          row.part.supplier_part_number ?? '',
          row.part.rack ?? '',
          row.quantity,
          row.minimum,
          row.suggestedOrderQty,
          row.buyPrice.toFixed(2),
          row.estimatedLineCost.toFixed(2),
          row.status,
        ]
          .map(escapeCsvCell)
          .join(',')
      );
    }
    const blob = new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `galaxy-autoparts-reorder-${getLocalDateIso()}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="part-modal reorder-modal" role="dialog" aria-modal="true" aria-labelledby="reorder-title">
        <div className="modal-heading">
          <div>
            <span className="eyebrow">PURCHASING</span>
            <h2 id="reorder-title">Reorder list</h2>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="Close reorder list">
            <X size={19} />
          </button>
        </div>

        <div className="reorder-summary">
          <div className="reorder-stat">
            <span>Parts to reorder</span>
            <strong>{totals.count}</strong>
          </div>
          <div className="reorder-stat stat-red">
            <span>Out of stock</span>
            <strong>{totals.outOfStock}</strong>
          </div>
          <div className="reorder-stat stat-amber">
            <span>Low stock</span>
            <strong>{totals.lowStock}</strong>
          </div>
          <div className="reorder-stat stat-total">
            <span>Est. reorder cost</span>
            <strong>₹{formatRupees(totals.totalCost)}</strong>
          </div>
        </div>

        {error && (
          <div className="feedback-notice manage-feedback feedback-error" role="alert">
            <span>{error}</span>
            <button type="button" className="notice-dismiss" aria-label="Dismiss error" onClick={() => setError('')}>
              <X size={14} />
            </button>
          </div>
        )}

        <div className="manage-toolbar reorder-toolbar">
          <label className="search-box manage-search">
            <Search size={15} />
            <input
              aria-label="Search reorder list"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Filter by name, part no., category or supplier"
            />
          </label>
          <div className="reorder-toolbar-actions">
            <button className="button button-outline" type="button" disabled={refreshing} onClick={handleRefresh}>
              <RotateCcw size={14} /> {refreshing ? 'Refreshing…' : 'Refresh'}
            </button>
            <button className="button button-primary" type="button" disabled={filteredRows.length === 0} onClick={downloadCsv}>
              <Download size={14} /> Download CSV
            </button>
          </div>
        </div>

        {isFiltered && (
          <p className="reorder-filtered-note" role="status">
            Showing <strong>{filteredRows.length}</strong> of <strong>{totals.count}</strong> reorder parts · Filtered subtotal: <strong>₹{formatRupees(filteredSubtotal)}</strong>
          </p>
        )}

        {reorderRows.length === 0 ? (
          <div className="manage-state">
            <strong>Nothing needs reorder right now.</strong>
            <span>All active parts are above their minimum stock levels.</span>
          </div>
        ) : filteredRows.length === 0 ? (
          <div className="manage-state">
            <strong>No matching reorder parts</strong>
            <span>Try a different search term.</span>
          </div>
        ) : (
          <>
            <div className="reorder-table-wrap">
              <table className="reorder-table">
                <thead>
                  <tr>
                    <th>PART</th>
                    <th>CATEGORY</th>
                    <th>SUPPLIER</th>
                    <th>RACK</th>
                    <th className="align-right">QTY / MIN</th>
                    <th className="align-right">ORDER QTY</th>
                    <th className="align-right">BUY</th>
                    <th className="align-right">EST. COST</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRows.map((row) => (
                    <tr key={row.part.id ?? row.part.number}>
                      <td>
                        <div className="part-name">{row.part.name}</div>
                        <code>{row.part.number}</code>
                      </td>
                      <td>{row.part.category || '—'}</td>
                      <td>
                        <div className="reorder-supplier">{row.supplierDisplay}</div>
                        {row.part.supplier_part_number && (
                          <div className="part-supplier">Sup. #: {row.part.supplier_part_number}</div>
                        )}
                      </td>
                      <td><span className="rack-label">{row.part.rack || '—'}</span></td>
                      <td className="align-right">
                        <span className={`quantity ${row.quantity === 0 ? 'quantity-empty' : ''}`}>
                          {row.quantity}<span> / {row.minimum}</span>
                        </span>
                      </td>
                      <td className="align-right"><strong>{row.suggestedOrderQty}</strong></td>
                      <td className="align-right price-cell">₹{formatRupees(row.buyPrice)}</td>
                      <td className="align-right price-cell"><strong>₹{formatRupees(row.estimatedLineCost)}</strong></td>
                      <td>
                        <span className={`status-pill status-${row.status.toLowerCase().replaceAll(' ', '-')}`}>
                          {row.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="reorder-cards">
              {filteredRows.map((row) => (
                <article className="manage-card reorder-card" key={row.part.id ?? row.part.number}>
                  <div className="manage-card-main">
                    <div className="manage-card-head">
                      <strong>{row.part.name}</strong>
                      <span className={`status-pill status-${row.status.toLowerCase().replaceAll(' ', '-')}`}>
                        {row.status}
                      </span>
                    </div>
                    <div className="manage-card-meta">
                      <span><code>{row.part.number}</code></span>
                      {row.part.category && <span>{row.part.category}</span>}
                      <span>Supplier: {row.supplierDisplay}</span>
                      {row.part.supplier_part_number && <span>Sup. #: {row.part.supplier_part_number}</span>}
                      <span>Rack: {row.part.rack || '—'}</span>
                    </div>
                    <div className="reorder-card-grid">
                      <span>QTY / MIN<b>{row.quantity} / {row.minimum}</b></span>
                      <span>ORDER QTY<b>{row.suggestedOrderQty}</b></span>
                      <span>BUY<b>₹{formatRupees(row.buyPrice)}</b></span>
                      <span>EST. COST<b>₹{formatRupees(row.estimatedLineCost)}</b></span>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          </>
        )}

        <p className="reorder-footnote">
          Sorted out of stock first, then low stock (within each by supplier, then part name). Order qty = max(min × 2 − qty, min).
        </p>

        <div className="modal-actions">
          <button className="button button-outline" type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </section>
    </div>
  );
}

function Filter({ label, value, options, onChange }) {
  return <label className="select-filter"><span>{label}</span><select value={value} onChange={(event) => onChange(event.target.value)}>{options.map((option) => <option key={option}>{option}</option>)}</select></label>;
}

function formatQuantity(part) {
  const units = { piece: 'pcs', pair: 'pair', set: 'set', kit: 'kit', bottle: 'bottle', pack: 'pack', roll: 'roll' };
  return `${part.quantity} ${units[part.unit] ?? part.unit} · Min ${part.minimum}`;
}

async function fetchAllApiParts(signal) {
  const limit = 200;
  let offset = 0;
  const collected = [];
  while (true) {
    const page = await getParts({ limit, offset }, { signal });
    const items = Array.isArray(page?.items) ? page.items : [];
    collected.push(...items.map(mapApiPartToUiPart));
    if (!page?.has_next || items.length === 0) break;
    offset += items.length;
  }
  return collected;
}

export default function App() {
  const [localParts, setLocalParts] = useState(readParts);
  const [apiParts, setApiParts] = useState([]);
  const [apiCategories, setApiCategories] = useState([]);
  const [apiSuppliers, setApiSuppliers] = useState([]);
  const [suppliersLoaded, setSuppliersLoaded] = useState(false);
  const [apiVehicles, setApiVehicles] = useState([]);
  const [vehiclesLoaded, setVehiclesLoaded] = useState(false);
  const [apiSummary, setApiSummary] = useState(null);
  const [dataMode, setDataMode] = useState('loading');
  const [query, setQuery] = useState('');
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [sort, setSort] = useState({ key: 'name', direction: 'asc' });
  const [editing, setEditing] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [installPrompt, setInstallPrompt] = useState(null);
  const [showInstallHelp, setShowInstallHelp] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [hideBuyPrices, setHideBuyPrices] = useState(() => localStorage.getItem(HIDE_BUY_PRICES_KEY) === 'true');
  const [apiStatus, setApiStatus] = useState('checking');
  const [currentUser, setCurrentUser] = useState(null);
  const [loginMessage, setLoginMessage] = useState('');
  const [isSaving, setIsSaving] = useState(false);
  const [adjustingId, setAdjustingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [notice, setNotice] = useState(null);
  const [showManageModal, setShowManageModal] = useState(false);
  const [showReorderModal, setShowReorderModal] = useState(false);
  const [retryingConnection, setRetryingConnection] = useState(false);
  const searchInputRef = useRef(null);

  useEffect(() => {
    function onKeyDown(event) {
      const target = event.target;
      const inField =
        target instanceof HTMLElement &&
        (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable);
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        searchInputRef.current?.focus();
      } else if (event.key === '/' && !inField && !showForm && !showManageModal && !showReorderModal) {
        event.preventDefault();
        searchInputRef.current?.focus();
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [showForm, showManageModal, showReorderModal]);

  function resetToLogin(message = '') {
    setCurrentUser(null);
    setApiParts([]);
    setApiCategories([]);
    setApiSuppliers([]);
    setSuppliersLoaded(false);
    setApiVehicles([]);
    setVehiclesLoaded(false);
    setApiSummary(null);
    setShowForm(false);
    setShowManageModal(false);
    setShowReorderModal(false);
    setEditing(null);
    setNotice(null);
    setLoginMessage(message);
    setApiStatus('connected');
    setDataMode('login');
  }

  function handleApiError(err) {
    if (err?.status === 401) {
      resetToLogin('Your session expired. Please sign in again.');
      return true;
    }
    return false;
  }

  async function loadApiSuppliers(signal) {
    try {
      const loadedSuppliers = await getSuppliers({ signal });
      if (signal?.aborted) return;
      setApiSuppliers(Array.isArray(loadedSuppliers) ? loadedSuppliers : []);
      setSuppliersLoaded(true);
    } catch (err) {
      if (signal?.aborted) return;
      if (handleApiError(err)) throw err;
    }
  }

  async function loadApiVehicles(signal) {
    try {
      const loadedVehicles = await getVehicles({ signal });
      if (signal?.aborted) return;
      setApiVehicles(Array.isArray(loadedVehicles) ? loadedVehicles : []);
      setVehiclesLoaded(true);
    } catch (err) {
      if (signal?.aborted) return;
      if (handleApiError(err)) throw err;
    }
  }

  async function refreshApiData(signal) {
    const [loadedParts, loadedCategories, loadedSummary] = await Promise.all([
      fetchAllApiParts(signal),
      getCategories({ signal }),
      getInventorySummary({ signal }),
    ]);
    if (signal?.aborted) return;
    setApiParts(loadedParts);
    setApiCategories(Array.isArray(loadedCategories) ? loadedCategories : []);
    setApiSummary(loadedSummary ?? null);
    try {
      await Promise.all([loadApiSuppliers(signal), loadApiVehicles(signal)]);
    } catch {
      // 401 already handled in loaders
    }
  }

  function handleUnavailable() {
    setApiStatus('offline');
    setDataMode(ALLOW_OFFLINE_DEMO ? 'offline' : 'unavailable');
  }

  async function runBackendCheck(signal) {
    try {
      const health = await getHealth({ signal, timeoutMs: 4000 });
      if (signal?.aborted) return;
      if (health?.status !== 'ok') {
        handleUnavailable();
        return;
      }
      setApiStatus('connected');
      try {
        const user = await getCurrentUser({ signal });
        if (signal?.aborted) return;
        setCurrentUser(user);
        await refreshApiData(signal);
        if (signal?.aborted) return;
        setDataMode('api');
      } catch (authErr) {
        if (signal?.aborted) return;
        if (authErr?.status === 401) {
          setCurrentUser(null);
          setDataMode('login');
        } else {
          handleUnavailable();
        }
      }
    } catch {
      if (!signal?.aborted) {
        handleUnavailable();
      }
    }
  }

  async function retryBackendConnection() {
    if (retryingConnection) return;
    setRetryingConnection(true);
    setApiStatus('checking');
    try {
      await runBackendCheck();
    } finally {
      setRetryingConnection(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    runBackendCheck(controller.signal);
    return () => controller.abort();
  }, []);

  async function handleLogin(username, password) {
    const user = await loginApi(username, password);
    setCurrentUser(user);
    setLoginMessage('');
    await refreshApiData();
    setApiStatus('connected');
    setDataMode('api');
  }

  async function handleLogout() {
    try {
      await logoutApi();
    } catch {
      // Clear local session state regardless of network hiccup
    }
    resetToLogin('');
  }
  useEffect(() => localStorage.setItem(STORAGE_KEY, JSON.stringify(localParts)), [localParts]);
  useEffect(() => localStorage.setItem(HIDE_BUY_PRICES_KEY, String(hideBuyPrices)), [hideBuyPrices]);
  useEffect(() => {
    const captureInstallPrompt = (event) => { event.preventDefault(); setInstallPrompt(event); };
    window.addEventListener('beforeinstallprompt', captureInstallPrompt);
    return () => window.removeEventListener('beforeinstallprompt', captureInstallPrompt);
  }, []);

  const isApiMode = dataMode === 'api';
  const isLoading = dataMode === 'loading';
  const isReadOnly = isApiMode || isLoading;
  const isOwnerRole = !isApiMode || currentUser?.role === 'owner';
  const canSeeBuyPrices = isOwnerRole && !hideBuyPrices;
  const parts = isApiMode ? apiParts : isLoading ? [] : localParts;

  const localSummary = useMemo(() => localParts.reduce((counts, part) => { counts[getPartStatus(part)] += 1; return counts; }, { Available: 0, 'Low Stock': 0, 'Out of Stock': 0 }), [localParts]);
  const localReorderCost = useMemo(() => localParts.reduce((total, part) => {
    if (getPartStatus(part) === 'Available') return total;
    const suggestedQuantity = Math.max(part.minimum * 2 - part.quantity, part.minimum);
    return total + suggestedQuantity * part.purchasePrice;
  }, 0), [localParts]);

  const summary = isApiMode && apiSummary
    ? { total: apiSummary.total_parts, Available: apiSummary.available, 'Low Stock': apiSummary.low_stock, 'Out of Stock': apiSummary.out_of_stock }
    : { total: localParts.length, ...localSummary };
  const estimatedReorderCost = isApiMode && apiSummary ? Number(apiSummary.estimated_reorder_cost) : localReorderCost;

  const options = useMemo(() => {
    const categories = isApiMode && apiCategories.length > 0
      ? [...new Set(apiCategories.map((cat) => cat.name).filter(Boolean))].sort()
      : [...new Set(parts.map((part) => part.category).filter(Boolean))].sort();
    return {
      types: [...new Set(parts.map((part) => part.type).filter(Boolean))].sort(),
      brands: [...new Set(parts.map((part) => part.brand).filter(Boolean))].sort(),
      categories,
    };
  }, [isApiMode, apiCategories, parts]);
  const vehicleMap = useMemo(
    () => new Map(apiVehicles.map((v) => [Number(v.id), v])),
    [apiVehicles]
  );
  const visible = useMemo(() => {
    const term = query.trim().toLowerCase();
    return parts.filter((part) => (!term || matchesSearch(part, term, isApiMode ? vehicleMap : null))
      && (filters.type === 'All types' || part.type === filters.type) && (filters.brand === 'All brands' || part.brand === filters.brand)
      && (filters.category === 'All categories' || part.category === filters.category) && (filters.status === 'All statuses' || getPartStatus(part) === filters.status))
      .sort((a, b) => { const x = a[sort.key], y = b[sort.key]; const n = typeof x === 'number' ? x - y : String(x).localeCompare(String(y)); return sort.direction === 'asc' ? n : -n; });
  }, [parts, query, filters, sort, isApiMode, vehicleMap]);
  async function savePart(partOrPayload) {
    if (isLoading) return;
    if (isApiMode) {
      setIsSaving(true);
      try {
        if (editing) {
          await updatePart(editing.id, partOrPayload);
          await refreshApiData();
          setNotice({ tone: 'success', text: `Updated ${partOrPayload.part_name} (${partOrPayload.part_number}).` });
        } else {
          await createPart(partOrPayload);
          await refreshApiData();
          setNotice({ tone: 'success', text: `Added ${partOrPayload.part_name} (${partOrPayload.part_number}).` });
        }
        setShowForm(false);
        setEditing(null);
      } catch (err) {
        if (handleApiError(err)) return;
        throw err;
      } finally {
        setIsSaving(false);
      }
      return;
    }
    if (editing) setLocalParts((current) => current.map((item) => item.number === editing.number ? partOrPayload : item));
    else setLocalParts((current) => [{ ...partOrPayload, id: crypto.randomUUID() }, ...current]);
    setShowForm(false); setEditing(null);
  }
  async function changeQuantity(part, amount) {
    if (isLoading || adjustingId !== null) return;
    if (isApiMode) {
      if (amount < 0 && part.quantity <= 0) {
        setNotice({ tone: 'error', text: `Insufficient stock: ${part.number} is already at 0.` });
        return;
      }
      setAdjustingId(part.id);
      const payload = amount > 0
        ? { quantity_change: amount, movement_type: 'stock_in', reason: 'Manual stock increase' }
        : { quantity_change: amount, movement_type: 'sale', reason: 'Manual stock decrease' };
      try {
        const result = await createStockMovement(part.id, payload);
        await refreshApiData();
        setNotice({
          tone: 'success',
          text: `Updated ${part.number} stock: ${result.previous_quantity} → ${result.new_quantity}.`,
        });
      } catch (err) {
        if (handleApiError(err)) return;
        setNotice({ tone: 'error', text: err?.message || `Could not adjust stock for ${part.number}.` });
        try {
          await refreshApiData();
        } catch (refreshErr) {
          handleApiError(refreshErr);
        }
      } finally {
        setAdjustingId(null);
      }
      return;
    }
    setLocalParts((current) => current.map((item) => item.number === part.number ? normalizePart({ ...item, quantity: Math.max(0, item.quantity + amount) }) : item));
  }
  async function deletePart(part) {
    if (isLoading || deletingId !== null) return;
    if (isApiMode && !isOwnerRole) {
      setNotice({ tone: 'error', text: 'Only the owner can delete parts.' });
      return;
    }
    if (!window.confirm(`Remove ${part.name} (${part.number}) from inventory?`)) return;
    if (isApiMode) {
      setDeletingId(part.id);
      try {
        await deleteApiPart(part.id);
        await refreshApiData();
        setNotice({ tone: 'success', text: `Deleted ${part.name} (${part.number}).` });
      } catch (err) {
        if (handleApiError(err)) return;
        setNotice({ tone: 'error', text: err?.message || `Could not delete ${part.name}.` });
      } finally {
        setDeletingId(null);
      }
      return;
    }
    setLocalParts((current) => current.filter((item) => item.number !== part.number));
  }
  function openAdd() {
    if (isLoading) return;
    setEditing(null);
    setShowForm(true);
    if (isApiMode) {
      loadApiSuppliers().catch(() => {});
      loadApiVehicles().catch(() => {});
    }
  }
  function openEdit(part) {
    if (isLoading) return;
    setEditing(part);
    setShowForm(true);
    if (isApiMode) {
      loadApiSuppliers().catch(() => {});
      loadApiVehicles().catch(() => {});
    }
  }
  function resetDemoData() {
    if (isReadOnly) return;
    if (window.confirm('Replace this saved inventory with the latest 111-part sample catalog? Your current inventory changes will be lost.')) {
      localStorage.removeItem(STORAGE_KEY);
      setLocalParts(seedParts);
      setFilters(EMPTY_FILTERS);
      setQuery('');
    }
  }
  async function installApp() {
    if (!installPrompt) { setShowInstallHelp(true); return; }
    await installPrompt.prompt();
    setInstallPrompt(null);
  }
  function updateFilter(key, value) { setFilters((current) => ({ ...current, [key]: value })); }
  function toggleSort(key) { setSort((current) => ({ key, direction: current.key === key && current.direction === 'asc' ? 'desc' : 'asc' })); }
  function closeForm() { setShowForm(false); setEditing(null); }
  function closeManageModal() {
    setShowManageModal(false);
    if (isApiMode) {
      refreshApiData().catch((err) => handleApiError(err));
    }
  }
  const hasFilters = query !== '' || Object.values(filters).some((value) => !value.startsWith('All '));
  const activeFilterCount = Object.values(filters).filter((value) => !value.startsWith('All ')).length;

  const modeLabel = isApiMode ? 'Database connected' : isLoading ? 'Checking database...' : 'Offline - local data';
  if (dataMode === 'login') {
    return <LoginScreen onLogin={handleLogin} noticeMessage={loginMessage} />;
  }
  if (dataMode === 'unavailable') {
    return <ServerUnavailableScreen onRetry={retryBackendConnection} retrying={retryingConnection} />;
  }
  return <main className="app-shell">
    <header className="topbar"><a className="brand-mark" href="#top" aria-label="Galaxy AutoParts home"><Orbit size={21} /></a><div className="brand-name">Galaxy <span>AutoParts</span><small>INVENTORY</small></div><div className="topbar-right"><div className="status-indicators"><span className={`api-indicator api-${apiStatus}`} role="status" aria-live="polite" title={`Backend API: ${apiStatus}`}><span /> API {apiStatus}</span><span className={`saved-indicator mode-${dataMode}`}><span /> {modeLabel}</span>{isApiMode && currentUser && <span className="user-pill" title={`Signed in as ${currentUser.username} (${currentUser.role})`}><UserRound size={13} /> {currentUser.username} <small>{currentUser.role}</small></span>}</div><div className="header-actions">{isApiMode && currentUser?.role === 'owner' && <button className="button button-outline" type="button" title="Reorder list" aria-label="Reorder list" onClick={() => setShowReorderModal(true)}><ClipboardList size={15} /><span className="action-label">Reorder</span></button>}{isApiMode && currentUser?.role === 'owner' && <button className="button button-outline" type="button" title="Manage master data" aria-label="Manage master data" onClick={() => setShowManageModal(true)}><Orbit size={15} /><span className="action-label">Manage</span></button>}{isApiMode && <button className="button button-outline" type="button" title="Logout" aria-label="Logout" onClick={handleLogout}><LogOut size={15} /><span className="action-label">Logout</span></button>}<button className="button button-outline" title="Install app" aria-label="Install app" onClick={installApp}><Smartphone size={15} /><span className="action-label">Install</span></button><details className="settings-menu"><summary title="Settings" aria-label="Settings"><Settings2 size={16} /></summary>{isOwnerRole && <label className="settings-option"><input type="checkbox" checked={hideBuyPrices} onChange={(event) => setHideBuyPrices(event.target.checked)} /><Eye size={14} /> Hide buy prices</label>}<button type="button" disabled={isReadOnly} title={isReadOnly ? 'Reset is disabled in database mode' : undefined} onClick={(event) => { event.currentTarget.closest('details').open = false; resetDemoData(); }}><RotateCcw size={14} /> Reset demo data</button></details><button className="button button-primary add-button" disabled={isLoading} title={isLoading ? 'Checking database…' : undefined} onClick={openAdd}><Plus size={17} /><span className="action-label">Add part</span></button></div></div></header>
    <section className="page-heading" id="top"><div className="heading-copy"><span className="eyebrow"><Bike size={14} /> GALAXY AUTOPARTS SHOP</span><h1>Inventory</h1><p>Know what’s on the shelf, what needs a reorder, and where every part lives.</p></div>{isOwnerRole ? <div className="heading-meta"><span>EST. REORDER COST</span><strong>{isLoading ? '—' : `₹${formatRupees(estimatedReorderCost)}`} <small>to restock</small></strong></div> : <div className="heading-meta"><span>ACCESS LEVEL</span><strong>Staff <small>sell prices only</small></strong></div>}</section>
    <section className="summary-grid" aria-label="Inventory summary">
      <SummaryCard title="Total parts" value={isLoading ? '—' : summary.total} note="Across all categories" tone="tone-neutral" icon={Boxes} /><SummaryCard title="Available" value={isLoading ? '—' : summary.Available} note="Above minimum stock" tone="tone-green" icon={CircleCheck} /><SummaryCard title="Low stock" value={isLoading ? '—' : summary['Low Stock']} note="Reorder recommended" tone="tone-amber" icon={CircleAlert} /><SummaryCard title="Out of stock" value={isLoading ? '—' : summary['Out of Stock']} note="Needs replenishment" tone="tone-red" icon={CircleOff} />
    </section>
    <SnapshotInsights parts={parts} summary={summary} isLoading={isLoading} />
    <section className="inventory-section" aria-labelledby="parts-heading">
      {isApiMode && <div className="mode-notice" role="status">{isOwnerRole ? 'Database mode: Add, edit, delete and stock (+/-) save to PostgreSQL. Reset demo data is local-only.' : 'Database mode: Add, edit and stock (+/-) save to PostgreSQL. Reset demo data is local-only.'}</div>}
      {notice && <div className={`feedback-notice feedback-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}><span>{notice.text}</span><button type="button" className="notice-dismiss" aria-label="Dismiss notice" onClick={() => setNotice(null)}><X size={14} /></button></div>}
      <div className="section-heading"><div><span className="eyebrow">PARTS CATALOG</span><h2 id="parts-heading">All parts {hasFilters && !isLoading && <span>{visible.length}</span>}</h2></div><div className="section-tools"><span className="updated-label"><IndianRupee size={13} /> Prices in INR</span><button className="button button-outline desktop-clear" onClick={() => { setFilters(EMPTY_FILTERS); setQuery(''); }} disabled={!hasFilters}><SlidersHorizontal size={15} /> Clear filters</button></div></div>
      <div className="filter-bar"><label className="search-box"><Search size={17} /><input ref={searchInputRef} aria-label="Search parts" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, part no., supplier or vehicle" /><kbd>⌘ K /</kbd></label><button className="mobile-filter-toggle" aria-expanded={filtersOpen} aria-controls="inventory-filters" onClick={() => setFiltersOpen((open) => !open)}><SlidersHorizontal size={16} /> Filters{activeFilterCount > 0 && <span>{activeFilterCount}</span>}</button><div className={`filter-selects${filtersOpen ? ' filters-open' : ''}`} id="inventory-filters">
        <Filter label="TYPE" value={filters.type} options={['All types', ...options.types]} onChange={(v) => updateFilter('type', v)} /><Filter label="VEHICLE BRAND" value={filters.brand} options={['All brands', ...options.brands]} onChange={(v) => updateFilter('brand', v)} /><Filter label="CATEGORY" value={filters.category} options={['All categories', ...options.categories]} onChange={(v) => updateFilter('category', v)} /><Filter label="STATUS" value={filters.status} options={['All statuses', 'Available', 'Low Stock', 'Out of Stock']} onChange={(v) => updateFilter('status', v)} />
      </div>{hasFilters && <button className="mobile-clear" onClick={() => { setFilters(EMPTY_FILTERS); setQuery(''); }}>Clear filters</button>}</div>
      <div className="table-wrap"><table><thead><tr><th><button onClick={() => toggleSort('name')}>PART <ArrowUpDown size={12} /></button></th><th><button onClick={() => toggleSort('number')}>PART NUMBER <ArrowUpDown size={12} /></button></th><th>COMPATIBLE VEHICLE</th><th>CATEGORY</th><th>UNIT</th><th className="align-right"><button onClick={() => toggleSort('quantity')}>QTY / MIN <ArrowUpDown size={12} /></button></th><th>RACK</th><th className="align-right">PRICES</th><th>STATUS</th><th aria-label="Actions" /></tr></thead><tbody>
        {visible.map((part) => { const status = getPartStatus(part); const compat = isApiMode ? formatCompatibleVehiclesSummary(part, vehicleMap) : { text: part.vehicle, title: part.vehicle }; return <tr key={part.number}>
          <td><div className="part-name">{part.name}</div><div className="part-subline">{part.brand} <span>·</span> {part.type}</div>{isApiMode && (part.supplier_name || part.supplier_part_number) && <div className="part-supplier">{[part.supplier_name, part.supplier_part_number && `Sup. #: ${part.supplier_part_number}`].filter(Boolean).join(' · ')}</div>}</td><td><code>{part.number}</code></td><td className="vehicle-cell" title={compat.title}>{compat.text}</td><td><span className="category-label">{part.category}</span></td><td>{part.unit}</td><td className="align-right"><div className={`quantity ${status === 'Out of Stock' ? 'quantity-empty' : ''}`}>{part.quantity}<span> / {part.minimum}</span></div></td><td><span className="rack-label">{part.rack || '—'}</span></td><td className="align-right price-cell"><div className="price-stack">{canSeeBuyPrices && part.purchasePrice !== null && <span><small>Buy</small> ₹{formatRupees(part.purchasePrice)}</span>}<span><small>Sell</small> ₹{formatRupees(part.sellingPrice)}</span></div></td><td><span className={`status-pill status-${status.toLowerCase().replaceAll(' ', '-')}`}>{status}</span></td><td><PartActions part={part} onQuantityChange={changeQuantity} onEdit={openEdit} onDelete={deletePart} stockDisabled={isLoading || adjustingId === part.id || deletingId === part.id} editDisabled={isLoading || adjustingId === part.id || deletingId === part.id} deleteDisabled={isLoading || adjustingId === part.id || deletingId === part.id} showDelete={isOwnerRole} /></td>
        </tr>; })}
      </tbody></table>{isLoading ? <div className="empty-state"><strong>Loading inventory from database…</strong><span>Checking backend connection.</span></div> : visible.length === 0 && <div className="empty-state"><Search size={22} /><strong>No matching parts</strong><span>Try a different search or clear the selected filters.</span></div>}</div>
      <div className="mobile-catalog">{visible.map((part) => { const status = getPartStatus(part); const compat = isApiMode ? formatCompatibleVehiclesSummary(part, vehicleMap) : { text: part.vehicle, title: part.vehicle }; const metadata = [...new Set([part.brand, part.type, part.category].filter(Boolean))]; return <article className="mobile-part" key={part.number}>
        <div className="mobile-part-head"><div><div className="part-name">{part.name}</div><code>{part.number}</code></div><span className={`status-pill status-${status.toLowerCase().replaceAll(' ', '-')}`}>{status}</span></div>
        <p className="mobile-vehicle" title={compat.title}>{compat.text}</p><div className="mobile-part-meta">{metadata.join(' · ')}</div>
        {isApiMode && (part.supplier_name || part.supplier_part_number) && <div className="part-supplier">{[part.supplier_name, part.supplier_part_number && `Sup. #: ${part.supplier_part_number}`].filter(Boolean).join(' · ')}</div>}
        <div className="mobile-part-grid"><span>STOCK<b>{formatQuantity(part)}</b></span><span>RACK<b>{part.rack || '—'}</b></span>{canSeeBuyPrices && part.purchasePrice !== null && <span>BUY<b>₹{formatRupees(part.purchasePrice)}</b></span>}<span>SELL<b>₹{formatRupees(part.sellingPrice)}</b></span></div>
        <PartActions part={part} onQuantityChange={changeQuantity} onEdit={openEdit} onDelete={deletePart} stockDisabled={isLoading || adjustingId === part.id || deletingId === part.id} editDisabled={isLoading || adjustingId === part.id || deletingId === part.id} deleteDisabled={isLoading || adjustingId === part.id || deletingId === part.id} showDelete={isOwnerRole} />
      </article>; })}</div>
      <footer className="table-footer"><span>Showing <strong>{visible.length}</strong> of <strong>{parts.length}</strong> parts</span><span>Stock status updates automatically from quantity and minimum</span></footer>
    </section>
    <footer className="app-footer"><span>GALAXY AUTOPARTS <span className="footer-dot">·</span> SAMPLE CATALOG</span><span>Reference prices only. Confirm supplier rates before purchase.</span></footer>
    {showForm && <PartForm initialPart={editing} existingParts={parts} isApiMode={isApiMode} canEditBuyPrice={isOwnerRole} apiCategories={apiCategories} apiSuppliers={apiSuppliers} suppliersLoaded={suppliersLoaded} apiVehicles={apiVehicles} vehiclesLoaded={vehiclesLoaded} isSaving={isSaving} onClose={closeForm} onSave={savePart} />}
    {showManageModal && isApiMode && currentUser?.role === 'owner' && <ManageModal onClose={closeManageModal} onAuthError={handleApiError} onCategoriesChanged={setApiCategories} />}
    {showReorderModal && isApiMode && currentUser?.role === 'owner' && <ReorderModal parts={apiParts} onClose={() => setShowReorderModal(false)} onRefresh={() => refreshApiData().catch((err) => { if (!handleApiError(err)) throw err; })} />}
    {showInstallHelp && <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setShowInstallHelp(false)}><section className="part-modal install-modal" role="dialog" aria-modal="true" aria-labelledby="install-title"><div className="modal-heading"><div><span className="eyebrow">GALAXY AUTOPARTS</span><h2 id="install-title">Install on your device</h2></div><button className="icon-button" onClick={() => setShowInstallHelp(false)} aria-label="Close install help"><X size={19} /></button></div><p><strong>iPhone or iPad:</strong> open this page in Safari, tap Share, then choose Add to Home Screen.</p><p><strong>Android:</strong> open this page in Chrome and choose Install app from the browser menu.</p><p><strong>Computer:</strong> use the install icon in your browser’s address bar when available.</p><div className="modal-actions"><button className="button button-primary" onClick={() => setShowInstallHelp(false)}>Done</button></div></section></div>}
  </main>;
}

function matchesSearch(part, term, vehicleMap = null) {
  const cleanTerm = term.trim().toLowerCase();
  if (!cleanTerm) return true;
  const compatSearch = vehicleMap && Array.isArray(part.compatible_vehicle_ids)
    ? formatCompatibleVehiclesSummary(part, vehicleMap).searchText
    : (Array.isArray(part.compatible_vehicle_summaries) ? part.compatible_vehicle_summaries.join(' ') : '');
  const searchable = [part.name, part.number, part.brand, part.vehicle, compatSearch, part.category, part.type, part.unit, part.notes, part.supplier_name, part.supplier_part_number]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
  const words = new Set(searchable.split(/[^a-z0-9._-]+/).filter(Boolean));
  const aliases = { wire: ['cable'], indicator: ['turn signal'], turn: ['indicator'], signal: ['indicator'], bearing: ['wheel bearing', 'cone set'], oil: ['engine oil', 'gear oil', 'fork oil'], lever: ['clutch lever', 'brake lever'] };
  return cleanTerm.split(/\s+/).every((word) => searchable.includes(word) || words.has(word) || aliases[word]?.some((alias) => searchable.includes(alias)));
}