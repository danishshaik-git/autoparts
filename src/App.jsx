import { useEffect, useMemo, useState } from 'react';
import { ArrowUpDown, Bike, Boxes, CircleAlert, CircleCheck, CircleOff, Eye, EyeOff, IndianRupee, LogOut, Orbit, Pencil, Plus, RotateCcw, Search, Settings2, SlidersHorizontal, Smartphone, Trash2, UserRound, X } from 'lucide-react';
import { formatRupees, getPartStatus, normalizePart, seedParts } from './data.js';
import { buildNotesWithDisplayMeta, createPart, createStockMovement, deletePart as deleteApiPart, getCategories, getCurrentUser, getHealth, getInventorySummary, getParts, login as loginApi, logout as logoutApi, mapApiPartToUiPart, updatePart } from './api.js';

const STORAGE_KEY = 'parts-desk.inventory.v1';
const HIDE_BUY_PRICES_KEY = 'parts-desk.hide-buy-prices';
const EMPTY_FILTERS = { type: 'All types', brand: 'All brands', category: 'All categories', status: 'All statuses' };

function readParts() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return Array.isArray(stored) ? stored.map((part, index) => normalizePart(part, `saved-${index + 1}`)) : seedParts;
  } catch { return seedParts; }
}

function SummaryCard({ title, value, note, tone, icon: Icon }) {
  return <article className={`summary-card ${tone}`}><div className="summary-top"><span>{title}</span><Icon size={18} /></div><strong>{value}</strong><small>{note}</small></article>;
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

function PartForm({ initialPart, existingParts, isApiMode = false, canEditBuyPrice = true, apiCategories = [], isSaving = false, onClose, onSave }) {
  const [form, setForm] = useState(initialPart ? { ...initialPart, purchasePrice: initialPart.purchasePrice ?? 0 } : { name: '', number: '', type: 'Bike', brand: '', vehicle: '', category: '', quantity: 0, minimum: 1, rack: '', purchasePrice: 0, sellingPrice: 0, unit: 'piece', supplierName: '' });
  const [error, setError] = useState('');
  function update(event) {
    const { name, value } = event.target;
    setForm((current) => ({ ...current, [name]: ['quantity', 'minimum', 'purchasePrice', 'sellingPrice'].includes(name) ? Number(value) : value }));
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
      const payload = {
        part_name: form.name.trim(),
        part_number: number,
        brand: form.brand.trim() || null,
        category_id: matchedCategory.id,
        supplier_id: initialPart ? (initialPart.supplier_id ?? null) : null,
        quantity: Math.max(0, Math.trunc(Number(form.quantity) || 0)),
        minimum_stock: Math.max(0, Math.trunc(Number(form.minimum) || 0)),
        unit: form.unit || 'piece',
        rack_location: form.rack.trim() || null,
        selling_price: Number(form.sellingPrice || 0).toFixed(2),
        notes,
        compatible_vehicle_ids: initialPart ? (initialPart.compatible_vehicle_ids ?? []) : [],
      };
      if (canEditBuyPrice) {
        payload.purchase_price = Number(form.purchasePrice || 0).toFixed(2);
      }
      try {
        await onSave(payload);
      } catch (err) {
        setError(err?.message || 'Could not save part to database.');
      }
      return;
    }
    await onSave(normalizePart({ ...form, id: initialPart?.id ?? crypto.randomUUID(), name: form.name.trim(), number, vehicle: form.vehicle.trim(), category: form.category.trim(), brand: form.brand.trim() || 'Universal' }));
  }
  const categoryNames = [...new Set(apiCategories.map((c) => c.name).filter(Boolean))].sort();
  return <div className="modal-backdrop" onMouseDown={(event) => !isSaving && event.target === event.currentTarget && onClose()}><section className="part-modal" role="dialog" aria-modal="true" aria-labelledby="form-title">
    <div className="modal-heading"><div><span className="eyebrow">INVENTORY RECORD</span><h2 id="form-title">{initialPart ? 'Edit part' : 'Add a part'}</h2></div><button className="icon-button" type="button" disabled={isSaving} onClick={onClose} aria-label="Close form"><X size={19} /></button></div>
    <form onSubmit={submit}><div className="form-grid">
      <label className="field span-2">Part name<input autoFocus name="name" value={form.name} onChange={update} placeholder="e.g. Front brake pad set" /></label>
      <label className="field">Part number<input name="number" value={form.number} onChange={update} placeholder="e.g. HRO-SPL-BRK01" /></label>
      <label className="field">Brand<input name="brand" value={form.brand} onChange={update} placeholder="e.g. Hero" /></label>
      <label className="field">Part type<select name="type" value={form.type} onChange={update}>{['Bike', 'Scooter', 'Moped', 'Three-Wheeler', 'Universal', 'Scooter (EV)'].map((type) => <option key={type}>{type}</option>)}</select></label>
      <label className="field">Category{isApiMode ? <select name="category" value={form.category} onChange={update}><option value="">Select category…</option>{categoryNames.map((cat) => <option key={cat} value={cat}>{cat}</option>)}</select> : <input name="category" value={form.category} onChange={update} placeholder="e.g. Brakes" />}</label>
      <label className="field span-2">Compatible vehicle{isApiMode ? ' (saved as unverified note)' : ''}<input name="vehicle" value={form.vehicle} onChange={update} placeholder="e.g. Hero Splendor Plus / HF Deluxe" /></label>
      <label className="field">Unit<select name="unit" value={form.unit} onChange={update}>{['piece', 'pair', 'set', 'kit', 'bottle', 'pack', 'roll'].map((unit) => <option key={unit}>{unit}</option>)}</select></label>
      <label className="field">Supplier<input name="supplierName" value={form.supplierName} onChange={update} disabled={isApiMode} placeholder={isApiMode ? 'Linked via supplier ID (coming later)' : 'Optional'} /></label>
      <label className="field">Quantity<input type="number" min="0" step="1" name="quantity" value={form.quantity} onChange={update} /></label>
      <label className="field">Minimum stock<input type="number" min="0" step="1" name="minimum" value={form.minimum} onChange={update} /></label>
      <label className="field">Rack location<input name="rack" value={form.rack} onChange={update} placeholder="e.g. A1" /></label>
      {canEditBuyPrice
        ? <div className="field-pair"><label className="field">Buy price<input type="number" min="0" step="0.01" name="purchasePrice" value={form.purchasePrice} onChange={update} /></label><label className="field">Sell price<input type="number" min="0" step="0.01" name="sellingPrice" value={form.sellingPrice} onChange={update} /></label></div>
        : <label className="field">Sell price<input type="number" min="0" step="0.01" name="sellingPrice" value={form.sellingPrice} onChange={update} /></label>}
    </div>{error && <p className="form-error" role="alert">{error}</p>}<div className="modal-actions"><button className="button button-quiet" type="button" disabled={isSaving} onClick={onClose}>Cancel</button><button className="button button-primary" type="submit" disabled={isSaving}>{isSaving ? 'Saving…' : initialPart ? 'Save changes' : 'Add to inventory'}</button></div></form>
  </section></div>;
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

  function resetToLogin(message = '') {
    setCurrentUser(null);
    setApiParts([]);
    setApiCategories([]);
    setApiSummary(null);
    setShowForm(false);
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
  }

  useEffect(() => {
    const controller = new AbortController();
    async function loadFromBackend() {
      try {
        const health = await getHealth({ signal: controller.signal, timeoutMs: 4000 });
        if (controller.signal.aborted) return;
        if (health?.status !== 'ok') {
          setApiStatus('offline');
          setDataMode('offline');
          return;
        }
        setApiStatus('connected');
        try {
          const user = await getCurrentUser({ signal: controller.signal });
          if (controller.signal.aborted) return;
          setCurrentUser(user);
          await refreshApiData(controller.signal);
          if (controller.signal.aborted) return;
          setDataMode('api');
        } catch (authErr) {
          if (controller.signal.aborted) return;
          if (authErr?.status === 401) {
            setCurrentUser(null);
            setDataMode('login');
          } else {
            setApiStatus('offline');
            setDataMode('offline');
          }
        }
      } catch {
        if (!controller.signal.aborted) {
          setApiStatus('offline');
          setDataMode('offline');
        }
      }
    }
    loadFromBackend();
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
  const visible = useMemo(() => {
    const term = query.trim().toLowerCase();
    return parts.filter((part) => (!term || matchesSearch(part, term))
      && (filters.type === 'All types' || part.type === filters.type) && (filters.brand === 'All brands' || part.brand === filters.brand)
      && (filters.category === 'All categories' || part.category === filters.category) && (filters.status === 'All statuses' || getPartStatus(part) === filters.status))
      .sort((a, b) => { const x = a[sort.key], y = b[sort.key]; const n = typeof x === 'number' ? x - y : String(x).localeCompare(String(y)); return sort.direction === 'asc' ? n : -n; });
  }, [parts, query, filters, sort]);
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
  function openEdit(part) { if (isLoading) return; setEditing(part); setShowForm(true); }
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
  const hasFilters = query !== '' || Object.values(filters).some((value) => !value.startsWith('All '));
  const activeFilterCount = Object.values(filters).filter((value) => !value.startsWith('All ')).length;

  const modeLabel = isApiMode ? 'Database connected' : isLoading ? 'Checking database...' : 'Offline - local data';
  if (dataMode === 'login') {
    return <LoginScreen onLogin={handleLogin} noticeMessage={loginMessage} />;
  }
  return <main className="app-shell">
    <header className="topbar"><a className="brand-mark" href="#top" aria-label="Galaxy AutoParts home"><Orbit size={21} /></a><div className="brand-name">Galaxy <span>AutoParts</span><small>INVENTORY</small></div><div className="topbar-right"><div className="status-indicators"><span className={`api-indicator api-${apiStatus}`} role="status" aria-live="polite" title={`Backend API: ${apiStatus}`}><span /> API {apiStatus}</span><span className={`saved-indicator mode-${dataMode}`}><span /> {modeLabel}</span>{isApiMode && currentUser && <span className="user-pill" title={`Signed in as ${currentUser.username} (${currentUser.role})`}><UserRound size={13} /> {currentUser.username} <small>{currentUser.role}</small></span>}</div><div className="header-actions">{isApiMode && <button className="button button-outline" type="button" title="Logout" aria-label="Logout" onClick={handleLogout}><LogOut size={15} /><span className="action-label">Logout</span></button>}<button className="button button-outline" title="Install app" aria-label="Install app" onClick={installApp}><Smartphone size={15} /><span className="action-label">Install</span></button><details className="settings-menu"><summary title="Settings" aria-label="Settings"><Settings2 size={16} /></summary>{isOwnerRole && <label className="settings-option"><input type="checkbox" checked={hideBuyPrices} onChange={(event) => setHideBuyPrices(event.target.checked)} /><Eye size={14} /> Hide buy prices</label>}<button type="button" disabled={isReadOnly} title={isReadOnly ? 'Reset is disabled in database mode' : undefined} onClick={(event) => { event.currentTarget.closest('details').open = false; resetDemoData(); }}><RotateCcw size={14} /> Reset demo data</button></details><button className="button button-primary add-button" disabled={isLoading} title={isLoading ? 'Checking database…' : undefined} onClick={() => setShowForm(true)}><Plus size={17} /><span className="action-label">Add part</span></button></div></div></header>
    <section className="page-heading" id="top"><div className="heading-copy"><span className="eyebrow"><Bike size={14} /> GALAXY AUTOPARTS SHOP</span><h1>Inventory</h1><p>Know what’s on the shelf, what needs a reorder, and where every part lives.</p></div>{isOwnerRole ? <div className="heading-meta"><span>EST. REORDER COST</span><strong>{isLoading ? '—' : `₹${formatRupees(estimatedReorderCost)}`} <small>to restock</small></strong></div> : <div className="heading-meta"><span>ACCESS LEVEL</span><strong>Staff <small>sell prices only</small></strong></div>}</section>
    <section className="summary-grid" aria-label="Inventory summary">
      <SummaryCard title="Total parts" value={isLoading ? '—' : summary.total} note="Across all categories" tone="tone-neutral" icon={Boxes} /><SummaryCard title="Available" value={isLoading ? '—' : summary.Available} note="Above minimum stock" tone="tone-green" icon={CircleCheck} /><SummaryCard title="Low stock" value={isLoading ? '—' : summary['Low Stock']} note="Reorder recommended" tone="tone-amber" icon={CircleAlert} /><SummaryCard title="Out of stock" value={isLoading ? '—' : summary['Out of Stock']} note="Needs replenishment" tone="tone-red" icon={CircleOff} />
    </section>
    <section className="inventory-section" aria-labelledby="parts-heading">
      {isApiMode && <div className="mode-notice" role="status">Database mode: Add, edit, delete and stock (+/-) save to PostgreSQL. Reset demo data is local-only.</div>}
      {notice && <div className={`feedback-notice feedback-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : 'status'}><span>{notice.text}</span><button type="button" className="notice-dismiss" aria-label="Dismiss notice" onClick={() => setNotice(null)}><X size={14} /></button></div>}
      <div className="section-heading"><div><span className="eyebrow">PARTS CATALOG</span><h2 id="parts-heading">All parts {hasFilters && !isLoading && <span>{visible.length}</span>}</h2></div><div className="section-tools"><span className="updated-label"><IndianRupee size={13} /> Prices in INR</span><button className="button button-outline desktop-clear" onClick={() => { setFilters(EMPTY_FILTERS); setQuery(''); }} disabled={!hasFilters}><SlidersHorizontal size={15} /> Clear filters</button></div></div>
      <div className="filter-bar"><label className="search-box"><Search size={17} /><input aria-label="Search parts" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, part no. or vehicle" /><kbd>⌘ K</kbd></label><button className="mobile-filter-toggle" aria-expanded={filtersOpen} aria-controls="inventory-filters" onClick={() => setFiltersOpen((open) => !open)}><SlidersHorizontal size={16} /> Filters{activeFilterCount > 0 && <span>{activeFilterCount}</span>}</button><div className={`filter-selects${filtersOpen ? ' filters-open' : ''}`} id="inventory-filters">
        <Filter label="TYPE" value={filters.type} options={['All types', ...options.types]} onChange={(v) => updateFilter('type', v)} /><Filter label="VEHICLE BRAND" value={filters.brand} options={['All brands', ...options.brands]} onChange={(v) => updateFilter('brand', v)} /><Filter label="CATEGORY" value={filters.category} options={['All categories', ...options.categories]} onChange={(v) => updateFilter('category', v)} /><Filter label="STATUS" value={filters.status} options={['All statuses', 'Available', 'Low Stock', 'Out of Stock']} onChange={(v) => updateFilter('status', v)} />
      </div>{hasFilters && <button className="mobile-clear" onClick={() => { setFilters(EMPTY_FILTERS); setQuery(''); }}>Clear filters</button>}</div>
      <div className="table-wrap"><table><thead><tr><th><button onClick={() => toggleSort('name')}>PART <ArrowUpDown size={12} /></button></th><th><button onClick={() => toggleSort('number')}>PART NUMBER <ArrowUpDown size={12} /></button></th><th>COMPATIBLE VEHICLE</th><th>CATEGORY</th><th>UNIT</th><th className="align-right"><button onClick={() => toggleSort('quantity')}>QTY / MIN <ArrowUpDown size={12} /></button></th><th>RACK</th><th className="align-right">PRICES</th><th>STATUS</th><th aria-label="Actions" /></tr></thead><tbody>
        {visible.map((part) => { const status = getPartStatus(part); return <tr key={part.number}>
          <td><div className="part-name">{part.name}</div><div className="part-subline">{part.brand} <span>·</span> {part.type}</div></td><td><code>{part.number}</code></td><td className="vehicle-cell" title={part.vehicle}>{part.vehicle}</td><td><span className="category-label">{part.category}</span></td><td>{part.unit}</td><td className="align-right"><div className={`quantity ${status === 'Out of Stock' ? 'quantity-empty' : ''}`}>{part.quantity}<span> / {part.minimum}</span></div></td><td><span className="rack-label">{part.rack || '—'}</span></td><td className="align-right price-cell"><div className="price-stack">{canSeeBuyPrices && part.purchasePrice !== null && <span><small>Buy</small> ₹{formatRupees(part.purchasePrice)}</span>}<span><small>Sell</small> ₹{formatRupees(part.sellingPrice)}</span></div></td><td><span className={`status-pill status-${status.toLowerCase().replaceAll(' ', '-')}`}>{status}</span></td><td><PartActions part={part} onQuantityChange={changeQuantity} onEdit={openEdit} onDelete={deletePart} stockDisabled={isLoading || adjustingId === part.id || deletingId === part.id} editDisabled={isLoading || adjustingId === part.id || deletingId === part.id} deleteDisabled={isLoading || adjustingId === part.id || deletingId === part.id} showDelete={isOwnerRole} /></td>
        </tr>; })}
      </tbody></table>{isLoading ? <div className="empty-state"><strong>Loading inventory from database…</strong><span>Checking backend connection.</span></div> : visible.length === 0 && <div className="empty-state"><Search size={22} /><strong>No matching parts</strong><span>Try a different search or clear the selected filters.</span></div>}</div>
      <div className="mobile-catalog">{visible.map((part) => { const status = getPartStatus(part); const metadata = [...new Set([part.brand, part.type, part.category].filter(Boolean))]; return <article className="mobile-part" key={part.number}>
        <div className="mobile-part-head"><div><div className="part-name">{part.name}</div><code>{part.number}</code></div><span className={`status-pill status-${status.toLowerCase().replaceAll(' ', '-')}`}>{status}</span></div>
        <p className="mobile-vehicle">{part.vehicle}</p><div className="mobile-part-meta">{metadata.join(' · ')}</div>
        <div className="mobile-part-grid"><span>STOCK<b>{formatQuantity(part)}</b></span><span>RACK<b>{part.rack || '—'}</b></span>{canSeeBuyPrices && part.purchasePrice !== null && <span>BUY<b>₹{formatRupees(part.purchasePrice)}</b></span>}<span>SELL<b>₹{formatRupees(part.sellingPrice)}</b></span></div>
        <PartActions part={part} onQuantityChange={changeQuantity} onEdit={openEdit} onDelete={deletePart} stockDisabled={isLoading || adjustingId === part.id || deletingId === part.id} editDisabled={isLoading || adjustingId === part.id || deletingId === part.id} deleteDisabled={isLoading || adjustingId === part.id || deletingId === part.id} showDelete={isOwnerRole} />
      </article>; })}</div>
      <footer className="table-footer"><span>Showing <strong>{visible.length}</strong> of <strong>{parts.length}</strong> parts</span><span>Stock status updates automatically from quantity and minimum</span></footer>
    </section>
    <footer className="app-footer"><span>GALAXY AUTOPARTS <span className="footer-dot">·</span> SAMPLE CATALOG</span><span>Reference prices only. Confirm supplier rates before purchase.</span></footer>
    {showForm && <PartForm initialPart={editing} existingParts={parts} isApiMode={isApiMode} canEditBuyPrice={isOwnerRole} apiCategories={apiCategories} isSaving={isSaving} onClose={closeForm} onSave={savePart} />}
    {showInstallHelp && <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setShowInstallHelp(false)}><section className="part-modal install-modal" role="dialog" aria-modal="true" aria-labelledby="install-title"><div className="modal-heading"><div><span className="eyebrow">GALAXY AUTOPARTS</span><h2 id="install-title">Install on your device</h2></div><button className="icon-button" onClick={() => setShowInstallHelp(false)} aria-label="Close install help"><X size={19} /></button></div><p><strong>iPhone or iPad:</strong> open this page in Safari, tap Share, then choose Add to Home Screen.</p><p><strong>Android:</strong> open this page in Chrome and choose Install app from the browser menu.</p><p><strong>Computer:</strong> use the install icon in your browser’s address bar when available.</p><div className="modal-actions"><button className="button button-primary" onClick={() => setShowInstallHelp(false)}>Done</button></div></section></div>}
  </main>;
}

function matchesSearch(part, term) {
  const cleanTerm = term.trim().toLowerCase();
  if (!cleanTerm) return true;
  const searchable = [part.name, part.number, part.brand, part.vehicle, part.category, part.type, part.unit, part.notes]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
  const words = new Set(searchable.split(/[^a-z0-9._-]+/).filter(Boolean));
  const aliases = { wire: ['cable'], indicator: ['turn signal'], turn: ['indicator'], signal: ['indicator'], bearing: ['wheel bearing', 'cone set'], oil: ['engine oil', 'gear oil', 'fork oil'], lever: ['clutch lever', 'brake lever'] };
  return cleanTerm.split(/\s+/).every((word) => searchable.includes(word) || words.has(word) || aliases[word]?.some((alias) => searchable.includes(alias)));
}