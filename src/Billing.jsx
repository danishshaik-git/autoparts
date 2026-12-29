import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  Download,
  FileText,
  History,
  Minus,
  Plus,
  Printer,
  ReceiptText,
  Save,
  Search,
  Settings2,
  Share2,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import {
  createBill,
  deleteDraftBill,
  finalizeBill,
  getBill,
  getParts,
  getSalesSummary,
  getShopSettings,
  listBills,
  updateBill,
  updateShopSettings,
  voidBill,
} from './api.js';
import {
  buildBillPrintHtml,
  buildBillShareText,
  downloadBillHtml,
  formatBillDateTime,
  formatMoney,
  formatPaymentMode,
  openPrintWindow,
} from './billingPrint.js';
import './billing.css';

function round2(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function calcLine(line) {
  const qty = Math.max(0, Math.floor(Number(line.quantity) || 0));
  const unitPrice = Math.max(0, round2(line.unit_price));
  const gross = round2(qty * unitPrice);
  const discVal = Math.max(0, round2(line.discount_value));
  const discAmt =
    line.discount_type === 'percent'
      ? round2((gross * Math.min(100, discVal)) / 100)
      : Math.min(gross, discVal);
  const lineTotal = Math.max(0, round2(gross - discAmt));
  return { qty, unitPrice, gross, discAmt, lineTotal };
}

function calcBillTotals({ lines, overallType, overallValue, roundOffEnabled, paymentMode, amountPaidInput }) {
  const computedLines = lines.map(calcLine);
  const subtotal = round2(computedLines.reduce((acc, l) => acc + l.gross, 0));
  const itemDiscount = round2(computedLines.reduce((acc, l) => acc + l.discAmt, 0));
  const afterItem = round2(Math.max(0, subtotal - itemDiscount));
  const oVal = Math.max(0, round2(overallValue));
  const overallDiscount =
    overallType === 'percent'
      ? round2((afterItem * Math.min(100, oVal)) / 100)
      : Math.min(afterItem, oVal);
  const totalDiscount = round2(itemDiscount + overallDiscount);
  const netBeforeRound = round2(Math.max(0, afterItem - overallDiscount));
  const grandTotal = roundOffEnabled ? Math.round(netBeforeRound) : netBeforeRound;
  const roundOffAmount = round2(grandTotal - netBeforeRound);
  const amountPaid =
    amountPaidInput === '' || amountPaidInput === null || amountPaidInput === undefined
      ? paymentMode === 'credit'
        ? 0
        : grandTotal
      : Math.max(0, round2(amountPaidInput));
  const balanceDue = round2(Math.max(0, grandTotal - amountPaid));
  return {
    computedLines,
    subtotal,
    itemDiscount,
    overallDiscount,
    totalDiscount,
    roundOffAmount,
    grandTotal,
    amountPaid,
    balanceDue,
  };
}

function PrintPreviewModal({ bill, onClose }) {
  const [format, setFormat] = useState('58mm');
  const [shareNote, setShareNote] = useState('');

  const previewHtml = useMemo(() => buildBillPrintHtml(bill, format), [bill, format]);

  function handlePrint() {
    const ok = openPrintWindow(bill, format);
    if (!ok) {
      setShareNote('Popup blocked. Allow popups or use Download Receipt below.');
    }
  }

  async function handleShare() {
    const text = buildBillShareText(bill);
    try {
      if (navigator.share) {
        await navigator.share({
          title: `Bill ${bill.bill_number || 'Preview'}`,
          text,
        });
        setShareNote('');
        return;
      }
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        setShareNote('Bill summary copied to clipboard.');
        return;
      }
      downloadBillHtml(bill, format);
      setShareNote('Receipt HTML downloaded.');
    } catch {
      // User cancelled share dialog
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <section
        className="modal-card modal-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="print-preview-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div>
            <h2 id="print-preview-title">
              Print preview — {bill.bill_number || 'Draft'}
            </h2>
            <p className="modal-subtitle">Clean black-on-white customer bill (no GST)</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <div className="print-format-bar">
          {['58mm', '80mm', 'a4'].map((fmt) => (
            <button
              key={fmt}
              type="button"
              className={`billing-tab ${format === fmt ? 'active' : ''}`}
              onClick={() => setFormat(fmt)}
            >
              {fmt === '58mm' ? '58mm Thermal (2")' : fmt === '80mm' ? '80mm Thermal' : 'A4 Invoice'}
            </button>
          ))}
        </div>

        <div className="print-preview-stage">
          <iframe
            title="Bill print preview"
            className={`print-preview-frame fmt-${format}`}
            srcDoc={previewHtml}
          />
        </div>

        <p className="print-help-note">
          <strong>Desktop/Mac:</strong> Click Print to send to USB printer.{' '}
          <strong>Android:</strong> Use system print or RawBT-compatible thermal print service.{' '}
          <strong>iOS:</strong> Bluetooth thermal printers are not AirPrint — use Download/Share to open in your printer vendor app.
        </p>

        {shareNote && <div className="billing-notice success">{shareNote}</div>}

        <div className="modal-actions">
          <button className="button button-outline" type="button" onClick={() => downloadBillHtml(bill, format)}>
            <Download size={16} /> Download
          </button>
          <button className="button button-outline" type="button" onClick={handleShare}>
            <Share2 size={16} /> Share
          </button>
          <button className="button button-primary" type="button" onClick={handlePrint}>
            <Printer size={16} /> Print {format.toUpperCase()}
          </button>
        </div>
      </section>
    </div>
  );
}

function ShopSettingsModal({ settings, onSave, onClose, onAuthError }) {
  const [form, setForm] = useState({
    shop_name: settings?.shop_name || 'Galaxy AutoParts',
    address: settings?.address || '',
    phone: settings?.phone || '',
    footer_note: settings?.footer_note || 'Thank you for your business!',
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    if (!form.shop_name.trim()) {
      setError('Shop name is required.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const updated = await updateShopSettings({
        shop_name: form.shop_name.trim(),
        address: form.address.trim() || null,
        phone: form.phone.trim() || null,
        footer_note: form.footer_note.trim() || null,
      });
      onSave(updated);
      onClose();
    } catch (err) {
      if (!onAuthError(err)) setError(err.detail || err.message || 'Failed to save shop settings.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <section
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="shop-settings-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div>
            <h2 id="shop-settings-title">Bill header settings</h2>
            <p className="modal-subtitle">Shown on printed receipts (simple bill, no GST)</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close" onClick={onClose}>
            <X size={18} />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="bill-summary-stack">
          {error && <div className="billing-notice error">{error}</div>}
          <div className="bill-field">
            <label htmlFor="ss-name">Shop Name</label>
            <input
              id="ss-name"
              required
              value={form.shop_name}
              onChange={(e) => setForm((prev) => ({ ...prev, shop_name: e.target.value }))}
            />
          </div>
          <div className="bill-field">
            <label htmlFor="ss-address">Address</label>
            <textarea
              id="ss-address"
              rows={2}
              value={form.address}
              onChange={(e) => setForm((prev) => ({ ...prev, address: e.target.value }))}
            />
          </div>
          <div className="bill-field">
            <label htmlFor="ss-phone">Phone</label>
            <input
              id="ss-phone"
              value={form.phone}
              onChange={(e) => setForm((prev) => ({ ...prev, phone: e.target.value }))}
            />
          </div>
          <div className="bill-field">
            <label htmlFor="ss-footer">Footer / Thank-you note</label>
            <input
              id="ss-footer"
              value={form.footer_note}
              onChange={(e) => setForm((prev) => ({ ...prev, footer_note: e.target.value }))}
            />
          </div>
          <div className="modal-actions">
            <button className="button button-outline" type="button" onClick={onClose}>
              Cancel
            </button>
            <button className="button button-primary" type="submit" disabled={saving}>
              {saving ? 'Saving…' : 'Save settings'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default function Billing({ currentUser, onBack, onAuthError, onStockChanged }) {
  const isOwner = currentUser?.role === 'owner';
  const [tab, setTab] = useState('new');
  const [shopSettings, setShopSettings] = useState({
    shop_name: 'Galaxy AutoParts',
    address: '',
    phone: '',
    footer_note: 'Thank you for your business!',
  });
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [previewBill, setPreviewBill] = useState(null);
  const [notice, setNotice] = useState(null); // { type: 'error'|'success', text }

  // New bill state
  const [draftId, setDraftId] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const searchInputRef = useRef(null);

  const [lines, setLines] = useState([]);
  const [customerName, setCustomerName] = useState('');
  const [customerPhone, setCustomerPhone] = useState('');
  const [vehicleNumber, setVehicleNumber] = useState('');
  const [overallDiscountType, setOverallDiscountType] = useState('amount');
  const [overallDiscountValue, setOverallDiscountValue] = useState('0');
  const [roundOffEnabled, setRoundOffEnabled] = useState(false);
  const [paymentMode, setPaymentMode] = useState('cash');
  const [paymentDetails, setPaymentDetails] = useState('');
  const [amountPaidInput, setAmountPaidInput] = useState('');
  const [billNotes, setBillNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // History state
  const [bills, setBills] = useState([]);
  const [billsTotal, setBillsTotal] = useState(0);
  const [historySearch, setHistorySearch] = useState('');
  const [historyStatus, setHistoryStatus] = useState('');
  const [historyLoading, setHistoryLoading] = useState(false);
  const [voidTarget, setVoidTarget] = useState(null);
  const [voidReason, setVoidReason] = useState('');

  // Owner sales summary state
  const [salesPeriod, setSalesPeriod] = useState('today');
  const [salesData, setSalesData] = useState(null);
  const [salesLoading, setSalesLoading] = useState(false);

  useEffect(() => {
    getShopSettings()
      .then((data) => {
        if (data) setShopSettings(data);
      })
      .catch((err) => {
        onAuthError(err);
      });
  }, [onAuthError]);

  // Debounced server-side part search for New Bill
  useEffect(() => {
    const q = searchQuery.trim();
    if (q.length < 2) {
      setSearchResults([]);
      setSearching(false);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        const res = await getParts({ search: q, limit: 15, offset: 0 }, { signal: controller.signal });
        setSearchResults(Array.isArray(res?.items) ? res.items : []);
      } catch (err) {
        if (err?.name !== 'AbortError' && err?.cause?.name !== 'AbortError') {
          setSearchResults([]);
          if (!onAuthError(err)) {
            setNotice({ type: 'error', text: err.detail || err.message || 'Catalog search failed. Please retry.' });
          }
        }
      } finally {
        setSearching(false);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [searchQuery, onAuthError]);

  async function loadHistory() {
    setHistoryLoading(true);
    try {
      const res = await listBills({
        search: historySearch.trim() || undefined,
        status: historyStatus || undefined,
        limit: 50,
        offset: 0,
      });
      setBills(Array.isArray(res?.items) ? res.items : []);
      setBillsTotal(Number(res?.total ?? 0));
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Failed to load bills.' });
      }
    } finally {
      setHistoryLoading(false);
    }
  }

  async function loadSales(period = salesPeriod) {
    if (!isOwner) return;
    setSalesLoading(true);
    try {
      const res = await getSalesSummary(period);
      setSalesData(res);
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Failed to load sales summary.' });
      }
    } finally {
      setSalesLoading(false);
    }
  }

  useEffect(() => {
    if (tab === 'history') loadHistory();
    if (tab === 'sales' && isOwner) loadSales(salesPeriod);
  }, [tab, salesPeriod]); // eslint-disable-line react-hooks/exhaustive-deps

  function addPartToBill(part) {
    setNotice(null);
    const available = Number(part.stock?.quantity ?? part.quantity ?? 0);
    const sellPrice = Number(part.selling_price ?? 0);
    setLines((prev) => {
      const existingIdx = prev.findIndex((item) => item.part_id === part.id);
      if (existingIdx >= 0) {
        return prev.map((item, idx) =>
          idx === existingIdx ? { ...item, quantity: Number(item.quantity) + 1 } : item
        );
      }
      return [
        ...prev,
        {
          part_id: part.id,
          part_name: part.part_name,
          part_number: part.part_number || '',
          brand: part.brand || '',
          compatibility_text: part.compatibility_text || '',
          unit: part.stock?.unit || 'piece',
          available_stock: available,
          quantity: 1,
          mrp_price: sellPrice,
          unit_price: sellPrice.toFixed(2),
          discount_type: 'amount',
          discount_value: '0',
          update_part_selling_price: false,
        },
      ];
    });
    setSearchQuery('');
    setSearchResults([]);
    searchInputRef.current?.focus();
  }

  function updateLine(index, patch) {
    setLines((prev) => prev.map((line, i) => (i === index ? { ...line, ...patch } : line)));
  }

  function removeLine(index) {
    setLines((prev) => prev.filter((_, i) => i !== index));
  }

  function resetBillForm() {
    setDraftId(null);
    setLines([]);
    setCustomerName('');
    setCustomerPhone('');
    setVehicleNumber('');
    setOverallDiscountType('amount');
    setOverallDiscountValue('0');
    setRoundOffEnabled(false);
    setPaymentMode('cash');
    setPaymentDetails('');
    setAmountPaidInput('');
    setBillNotes('');
    setSearchQuery('');
    setSearchResults([]);
  }

  const live = useMemo(
    () =>
      calcBillTotals({
        lines,
        overallType: overallDiscountType,
        overallValue: overallDiscountValue,
        roundOffEnabled,
        paymentMode,
        amountPaidInput,
      }),
    [lines, overallDiscountType, overallDiscountValue, roundOffEnabled, paymentMode, amountPaidInput]
  );

  function buildPayload() {
    return {
      customer_name: customerName.trim() || null,
      customer_phone: customerPhone.trim() || null,
      vehicle_number: vehicleNumber.trim() || null,
      overall_discount_type: overallDiscountType,
      overall_discount_value: String(Math.max(0, round2(overallDiscountValue))),
      round_off_enabled: roundOffEnabled,
      payment_mode: paymentMode,
      payment_details: paymentDetails.trim() || null,
      amount_paid: amountPaidInput === '' ? null : String(Math.max(0, round2(amountPaidInput))),
      notes: billNotes.trim() || null,
      items: lines.map((line) => ({
        part_id: line.part_id,
        quantity: Math.max(1, Math.floor(Number(line.quantity) || 1)),
        unit_price: String(Math.max(0, round2(line.unit_price))),
        discount_type: line.discount_type,
        discount_value: String(Math.max(0, round2(line.discount_value))),
        update_part_selling_price: Boolean(isOwner && line.update_part_selling_price),
      })),
    };
  }

  function buildLocalPreviewBill() {
    return {
      id: draftId,
      bill_number: null,
      status: 'draft',
      customer_name: customerName.trim() || null,
      customer_phone: customerPhone.trim() || null,
      vehicle_number: vehicleNumber.trim() || null,
      subtotal: live.subtotal,
      total_discount: live.totalDiscount,
      round_off_amount: live.roundOffAmount,
      grand_total: live.grandTotal,
      payment_mode: paymentMode,
      payment_details: paymentDetails.trim() || null,
      amount_paid: live.amountPaid,
      balance_due: live.balanceDue,
      notes: billNotes.trim() || null,
      created_at: new Date().toISOString(),
      shop_settings: shopSettings,
      items: lines.map((line, i) => ({
        part_name_snapshot: line.part_name,
        part_number_snapshot: line.part_number,
        quantity: live.computedLines[i].qty,
        unit_price: live.computedLines[i].unitPrice,
        discount_type: line.discount_type,
        discount_value: Number(line.discount_value) || 0,
        discount_amount: live.computedLines[i].discAmt,
        line_total: live.computedLines[i].lineTotal,
      })),
    };
  }

  async function handleSaveDraft() {
    if (lines.length === 0) {
      setNotice({ type: 'error', text: 'Add at least one part to save a draft.' });
      return;
    }
    setSubmitting(true);
    setNotice(null);
    try {
      const payload = buildPayload();
      const saved = draftId ? await updateBill(draftId, payload) : await createBill(payload);
      setDraftId(saved.id);
      setNotice({ type: 'success', text: `Draft #${saved.id} saved.` });
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not save draft.' });
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleFinalize() {
    if (lines.length === 0) {
      setNotice({ type: 'error', text: 'Add at least one part to finalize a bill.' });
      return;
    }
    setSubmitting(true);
    setNotice(null);
    try {
      const payload = buildPayload();
      const saved = draftId ? await updateBill(draftId, payload) : await createBill(payload);
      const finalized = await finalizeBill(saved.id);
      setNotice({
        type: 'success',
        text: `Bill ${finalized.bill_number} finalized! Stock deducted automatically.`,
      });
      setPreviewBill(finalized);
      resetBillForm();
      if (onStockChanged) onStockChanged();
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not finalize bill.' });
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleOpenBillPreview(billId) {
    try {
      const full = await getBill(billId);
      setPreviewBill(full);
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not open bill.' });
      }
    }
  }

  async function handleResumeDraft(billId) {
    try {
      const full = await getBill(billId);
      setDraftId(full.id);
      setCustomerName(full.customer_name || '');
      setCustomerPhone(full.customer_phone || '');
      setVehicleNumber(full.vehicle_number || '');
      setOverallDiscountType(full.overall_discount_type || 'amount');
      setOverallDiscountValue(String(full.overall_discount_value ?? '0'));
      setRoundOffEnabled(Boolean(full.round_off_enabled));
      setPaymentMode(full.payment_mode || 'cash');
      setPaymentDetails(full.payment_details || '');
      setAmountPaidInput(String(full.amount_paid ?? ''));
      setBillNotes(full.notes || '');
      setLines(
        (full.items || []).map((item) => ({
          part_id: item.part_id,
          part_name: item.part_name_snapshot,
          part_number: item.part_number_snapshot || '',
          brand: item.brand_snapshot || '',
          compatibility_text: item.compatibility_snapshot || '',
          unit: item.unit_snapshot || 'piece',
          available_stock: null,
          quantity: item.quantity,
          mrp_price: Number(item.mrp_price ?? 0),
          unit_price: String(item.unit_price ?? '0'),
          discount_type: item.discount_type || 'amount',
          discount_value: String(item.discount_value ?? '0'),
          update_part_selling_price: Boolean(item.update_part_selling_price),
        }))
      );
      setTab('new');
      setNotice({ type: 'success', text: `Loaded draft #${full.id} for editing.` });
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not load draft.' });
      }
    }
  }

  async function handleDeleteDraft(billId) {
    try {
      await deleteDraftBill(billId);
      setNotice({ type: 'success', text: `Draft #${billId} deleted.` });
      loadHistory();
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not delete draft.' });
      }
    }
  }

  async function handleConfirmVoid(e) {
    e.preventDefault();
    if (!voidTarget || !voidReason.trim()) return;
    try {
      const voided = await voidBill(voidTarget.id, voidReason.trim());
      setNotice({
        type: 'success',
        text: `Bill ${voided.bill_number} voided. Stock restored automatically.`,
      });
      setVoidTarget(null);
      setVoidReason('');
      loadHistory();
      if (onStockChanged) onStockChanged();
    } catch (err) {
      if (!onAuthError(err)) {
        setNotice({ type: 'error', text: err.detail || err.message || 'Could not void bill.' });
      }
    }
  }

  return (
    <main className="billing-shell">
      <section className="billing-header">
        <div className="billing-title">
          <button
            className="button button-outline"
            type="button"
            style={{ marginBottom: 8, minHeight: 38 }}
            onClick={onBack}
          >
            <ArrowLeft size={15} /> Back to Inventory
          </button>
          <h1>Shop Billing</h1>
          <p>Simple cash/credit bills (no GST) · variable price &amp; discount · 58mm/80mm/A4 print</p>
        </div>
        <div className="billing-tabs" role="tablist" aria-label="Billing sections">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'new'}
            className={`billing-tab ${tab === 'new' ? 'active' : ''}`}
            onClick={() => setTab('new')}
          >
            <ReceiptText size={16} /> New Bill
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'history'}
            className={`billing-tab ${tab === 'history' ? 'active' : ''}`}
            onClick={() => setTab('history')}
          >
            <History size={16} /> Bills
          </button>
          {isOwner && (
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'sales'}
              className={`billing-tab ${tab === 'sales' ? 'active' : ''}`}
              onClick={() => setTab('sales')}
            >
              <BarChart3 size={16} /> Sales
            </button>
          )}
          {isOwner && (
            <button
              type="button"
              className="billing-tab"
              onClick={() => setShowSettingsModal(true)}
            >
              <Settings2 size={16} /> Bill Header
            </button>
          )}
        </div>
      </section>

      {notice && (
        <div className={`billing-notice ${notice.type}`} role="status">
          <span>{notice.text}</span>
          <button className="icon-button" type="button" aria-label="Dismiss" onClick={() => setNotice(null)}>
            <X size={16} />
          </button>
        </div>
      )}

      {tab === 'new' && (
        <section className="billing-grid">
          <div className="billing-panel">
            <h2>
              <Search size={17} /> Add parts from catalog
              {draftId && <span className="bill-status-badge bill-status-draft">Draft #{draftId}</span>}
            </h2>
            <div className="billing-search-box">
              <div className="billing-search-input-wrap">
                <Search size={16} />
                <input
                  ref={searchInputRef}
                  className="billing-search-input"
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && searchResults.length === 1) {
                      e.preventDefault();
                      addPartToBill(searchResults[0]);
                    }
                  }}
                  placeholder="Search part name, number, brand, or bike name…"
                  autoComplete="off"
                />
              </div>
              {lines.length > 0 && (
                <button className="button button-outline" type="button" onClick={resetBillForm}>
                  Clear
                </button>
              )}
            </div>

            {searching && <p className="modal-subtitle" style={{ marginTop: 8 }}>Searching catalog…</p>}
            {searchResults.length > 0 && (
              <div className="billing-search-results" role="listbox" aria-label="Matching parts">
                {searchResults.map((part) => {
                  const qty = Number(part.stock?.quantity ?? 0);
                  return (
                    <button
                      key={part.id}
                      type="button"
                      className="billing-search-row"
                      onClick={() => addPartToBill(part)}
                    >
                      <div className="billing-search-row-main">
                        <div className="billing-search-row-title">{part.part_name}</div>
                        <div className="billing-search-row-meta">
                          {part.part_number ? `${part.part_number} · ` : ''}
                          {part.brand ? `${part.brand} · ` : ''}
                          {part.compatibility_text ? part.compatibility_text.slice(0, 60) : 'Universal'}
                        </div>
                      </div>
                      <div className="billing-search-row-right">
                        <div><strong>₹{formatMoney(part.selling_price)}</strong></div>
                        <div style={{ color: qty > 0 ? '#86efac' : '#fca5a5' }}>Stock: {qty}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {lines.length === 0 ? (
              <div className="bill-empty">
                Search above to add parts to this bill. You can set any bill price and item/overall discount.
              </div>
            ) : (
              <div className="bill-lines">
                {lines.map((line, index) => {
                  const calc = live.computedLines[index];
                  const oversell =
                    line.available_stock !== null &&
                    line.available_stock !== undefined &&
                    calc.qty > line.available_stock;
                  return (
                    <article key={line.part_id} className="bill-line-card">
                      <div className="bill-line-head">
                        <div>
                          <div className="bill-line-title">{line.part_name}</div>
                          <div className="bill-line-meta">
                            {line.part_number && <span>Part No: <strong>{line.part_number}</strong></span>}
                            {line.brand && <span>{line.brand}</span>}
                            {line.mrp_price > 0 && <span>List/MRP: ₹{formatMoney(line.mrp_price)}</span>}
                            {line.available_stock !== null && (
                              <span>Stock: {line.available_stock}</span>
                            )}
                          </div>
                        </div>
                        <button
                          className="icon-button"
                          type="button"
                          aria-label={`Remove ${line.part_name}`}
                          onClick={() => removeLine(index)}
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>

                      <div className="bill-line-controls">
                        <div className="bill-field">
                          <label>Qty</label>
                          <div className="qty-stepper">
                            <button
                              type="button"
                              aria-label="Decrease quantity"
                              onClick={() => updateLine(index, { quantity: Math.max(1, Number(line.quantity) - 1) })}
                            >
                              <Minus size={14} />
                            </button>
                            <input
                              type="number"
                              min="1"
                              value={line.quantity}
                              onChange={(e) => updateLine(index, { quantity: Math.max(1, Number(e.target.value) || 1) })}
                            />
                            <button
                              type="button"
                              aria-label="Increase quantity"
                              onClick={() => updateLine(index, { quantity: Number(line.quantity) + 1 })}
                            >
                              <Plus size={14} />
                            </button>
                          </div>
                        </div>

                        <div className="bill-field">
                          <label>Bill Price (₹)</label>
                          <input
                            type="number"
                            min="0"
                            step="0.01"
                            value={line.unit_price}
                            onChange={(e) => updateLine(index, { unit_price: e.target.value })}
                          />
                        </div>

                        <div className="bill-field">
                          <label>Line Discount</label>
                          <div className="discount-combo">
                            <input
                              type="number"
                              min="0"
                              step="0.01"
                              value={line.discount_value}
                              onChange={(e) => updateLine(index, { discount_value: e.target.value })}
                            />
                            <button
                              type="button"
                              className="discount-toggle"
                              title="Toggle ₹ or %"
                              onClick={() =>
                                updateLine(index, {
                                  discount_type: line.discount_type === 'amount' ? 'percent' : 'amount',
                                })
                              }
                            >
                              {line.discount_type === 'percent' ? '%' : '₹'}
                            </button>
                          </div>
                        </div>

                        <div className="bill-line-total">
                          <div style={{ fontSize: '0.72rem', color: 'var(--muted)', fontWeight: 500 }}>
                            {calc.discAmt > 0 ? `Saved ₹${formatMoney(calc.discAmt)}` : 'Line total'}
                          </div>
                          ₹{formatMoney(calc.lineTotal)}
                        </div>
                      </div>

                      <div className="bill-line-foot">
                        {oversell ? (
                          <span className="oversell-warn">
                            Exceeds available stock ({line.available_stock}). Reduce qty or update stock before finalizing.
                          </span>
                        ) : (
                          <span />
                        )}
                        {isOwner && (
                          <label className="update-mrp-check">
                            <input
                              type="checkbox"
                              checked={Boolean(line.update_part_selling_price)}
                              onChange={(e) =>
                                updateLine(index, { update_part_selling_price: e.target.checked })
                              }
                            />
                            Also update master selling price
                          </label>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>

          <aside className="billing-panel bill-summary-stack">
            <h2><FileText size={17} /> Bill summary</h2>
            <div className="bill-customer-grid">
              <div className="bill-field">
                <label htmlFor="cust-name">Customer Name (optional)</label>
                <input
                  id="cust-name"
                  value={customerName}
                  onChange={(e) => setCustomerName(e.target.value)}
                  placeholder="Walk-in customer"
                />
              </div>
              <div className="bill-field">
                <label htmlFor="cust-phone">Phone (optional)</label>
                <input
                  id="cust-phone"
                  type="tel"
                  value={customerPhone}
                  onChange={(e) => setCustomerPhone(e.target.value)}
                  placeholder="Mobile number"
                />
              </div>
              <div className="bill-field">
                <label htmlFor="cust-veh">Vehicle No (optional)</label>
                <input
                  id="cust-veh"
                  value={vehicleNumber}
                  onChange={(e) => setVehicleNumber(e.target.value)}
                  placeholder="e.g. TS09AB1234"
                />
              </div>
              <div className="bill-field">
                <label htmlFor="overall-disc">Overall Discount</label>
                <div className="discount-combo">
                  <input
                    id="overall-disc"
                    type="number"
                    min="0"
                    step="0.01"
                    value={overallDiscountValue}
                    onChange={(e) => setOverallDiscountValue(e.target.value)}
                  />
                  <button
                    type="button"
                    className="discount-toggle"
                    onClick={() =>
                      setOverallDiscountType((t) => (t === 'amount' ? 'percent' : 'amount'))
                    }
                  >
                    {overallDiscountType === 'percent' ? '%' : '₹'}
                  </button>
                </div>
              </div>
              <label className="update-mrp-check">
                <input
                  type="checkbox"
                  checked={roundOffEnabled}
                  onChange={(e) => setRoundOffEnabled(e.target.checked)}
                />
                Round off grand total to nearest ₹1
              </label>
              <div className="bill-field">
                <label htmlFor="pay-mode">Payment Mode</label>
                <select
                  id="pay-mode"
                  value={paymentMode}
                  onChange={(e) => {
                    const next = e.target.value;
                    setPaymentMode(next);
                    if (next === 'credit') setAmountPaidInput('0');
                    else setAmountPaidInput('');
                  }}
                >
                  <option value="cash">Cash</option>
                  <option value="upi">UPI</option>
                  <option value="card">Card</option>
                  <option value="credit">Credit</option>
                  <option value="mixed">Mixed</option>
                </select>
              </div>
              {paymentMode === 'mixed' && (
                <div className="bill-field">
                  <label htmlFor="pay-details">Payment split note</label>
                  <input
                    id="pay-details"
                    value={paymentDetails}
                    onChange={(e) => setPaymentDetails(e.target.value)}
                    placeholder="e.g. Cash ₹200 + UPI ₹300"
                  />
                </div>
              )}
              <div className="bill-field">
                <label htmlFor="amt-paid">Amount Paid (blank = full paid)</label>
                <input
                  id="amt-paid"
                  type="number"
                  min="0"
                  step="0.01"
                  value={amountPaidInput}
                  onChange={(e) => setAmountPaidInput(e.target.value)}
                  placeholder={`₹${formatMoney(paymentMode === 'credit' ? 0 : live.grandTotal)}`}
                />
              </div>
              <div className="bill-field">
                <label htmlFor="bill-notes">Note (optional)</label>
                <input
                  id="bill-notes"
                  value={billNotes}
                  onChange={(e) => setBillNotes(e.target.value)}
                  placeholder="Terms or remarks"
                />
              </div>
            </div>

            <div className="bill-totals-box">
              <div className="bill-total-line">
                <span>Subtotal</span>
                <span>₹{formatMoney(live.subtotal)}</span>
              </div>
              {live.totalDiscount > 0 && (
                <div className="bill-total-line" style={{ color: '#86efac' }}>
                  <span>Total discount</span>
                  <span>-₹{formatMoney(live.totalDiscount)}</span>
                </div>
              )}
              {live.roundOffAmount !== 0 && (
                <div className="bill-total-line">
                  <span>Round off</span>
                  <span>{live.roundOffAmount > 0 ? '+' : ''}₹{formatMoney(live.roundOffAmount)}</span>
                </div>
              )}
              <div className="bill-total-line bill-total-grand">
                <span>Grand Total</span>
                <span>₹{formatMoney(live.grandTotal)}</span>
              </div>
              <div className="bill-total-line">
                <span>Amount Paid</span>
                <span>₹{formatMoney(live.amountPaid)}</span>
              </div>
              {live.balanceDue > 0 && (
                <div className="bill-total-line" style={{ color: '#fcd34d', fontWeight: 700 }}>
                  <span>Balance Due</span>
                  <span>₹{formatMoney(live.balanceDue)}</span>
                </div>
              )}
            </div>

            <div className="bill-actions-stack">
              <button
                type="button"
                className="button button-primary"
                disabled={submitting || lines.length === 0}
                onClick={handleFinalize}
              >
                <CheckCircle2 size={16} /> {submitting ? 'Finalizing…' : 'Finalize Bill & Print'}
              </button>
              <button
                type="button"
                className="button button-outline"
                disabled={submitting || lines.length === 0}
                onClick={handleSaveDraft}
              >
                <Save size={16} /> Save Draft
              </button>
              <button
                type="button"
                className="button button-outline"
                disabled={lines.length === 0}
                onClick={() => setPreviewBill(buildLocalPreviewBill())}
              >
                <Printer size={16} /> Preview / Print
              </button>
            </div>
          </aside>
        </section>
      )}

      {tab === 'history' && (
        <section className="billing-panel">
          <h2><History size={17} /> Bill history ({billsTotal})</h2>
          <form
            className="billing-filters"
            onSubmit={(e) => {
              e.preventDefault();
              loadHistory();
            }}
          >
            <input
              type="search"
              value={historySearch}
              onChange={(e) => setHistorySearch(e.target.value)}
              placeholder="Search bill no, customer, phone, or part…"
              style={{ flex: '1 1 240px' }}
            />
            <select value={historyStatus} onChange={(e) => setHistoryStatus(e.target.value)}>
              <option value="">All statuses</option>
              <option value="finalized">Finalized</option>
              <option value="draft">Draft</option>
              <option value="void">Void</option>
            </select>
            <button className="button button-primary" type="submit">
              Search
            </button>
          </form>

          {historyLoading ? (
            <div className="bill-empty">Loading bills…</div>
          ) : bills.length === 0 ? (
            <div className="bill-empty">No bills found yet.</div>
          ) : (
            <div className="billing-table-wrap">
              <table className="billing-table">
                <thead>
                  <tr>
                    <th>Bill No</th>
                    <th>Date</th>
                    <th>Customer</th>
                    <th>Items</th>
                    <th>Total</th>
                    <th>Paid / Due</th>
                    <th>Mode</th>
                    <th>Status</th>
                    <th>By</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {bills.map((b) => (
                    <tr key={b.id}>
                      <td><strong>{b.bill_number || `Draft #${b.id}`}</strong></td>
                      <td>{formatBillDateTime(b.finalized_at || b.created_at)}</td>
                      <td>
                        {b.customer_name || 'Walk-in'}
                        {b.customer_phone && <div className="modal-subtitle">{b.customer_phone}</div>}
                      </td>
                      <td>{b.item_count}</td>
                      <td><strong>₹{formatMoney(b.grand_total)}</strong></td>
                      <td>
                        ₹{formatMoney(b.amount_paid)}
                        {Number(b.balance_due) > 0 && (
                          <div style={{ color: '#fcd34d', fontSize: '0.78rem' }}>
                            Due: ₹{formatMoney(b.balance_due)}
                          </div>
                        )}
                      </td>
                      <td>{formatPaymentMode(b.payment_mode)}</td>
                      <td>
                        <span className={`bill-status-badge bill-status-${b.status}`}>
                          {b.status}
                        </span>
                      </td>
                      <td>{b.created_by_username}</td>
                      <td>
                        <div className="bill-row-actions">
                          <button
                            type="button"
                            className="button button-outline"
                            onClick={() => handleOpenBillPreview(b.id)}
                          >
                            <Printer size={13} /> Print
                          </button>
                          {b.status === 'draft' && (
                            <>
                              <button
                                type="button"
                                className="button button-outline"
                                onClick={() => handleResumeDraft(b.id)}
                              >
                                Edit
                              </button>
                              <button
                                type="button"
                                className="button button-outline"
                                onClick={() => handleDeleteDraft(b.id)}
                              >
                                Delete
                              </button>
                            </>
                          )}
                          {isOwner && b.status === 'finalized' && (
                            <button
                              type="button"
                              className="button button-outline"
                              onClick={() => {
                                setVoidTarget(b);
                                setVoidReason('');
                              }}
                            >
                              <XCircle size={13} /> Void
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === 'sales' && isOwner && (
        <section className="billing-panel">
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, marginBottom: 14 }}>
            <h2 style={{ margin: 0 }}><BarChart3 size={17} /> Sales summary</h2>
            <div className="billing-tabs">
              {['today', 'week', 'month', 'all'].map((p) => (
                <button
                  key={p}
                  type="button"
                  className={`billing-tab ${salesPeriod === p ? 'active' : ''}`}
                  onClick={() => setSalesPeriod(p)}
                >
                  {p === 'today' ? 'Today' : p === 'week' ? '7 Days' : p === 'month' ? 'This Month' : 'All'}
                </button>
              ))}
            </div>
          </div>

          {salesLoading || !salesData ? (
            <div className="bill-empty">Loading sales summary…</div>
          ) : (
            <>
              <div className="sales-kpi-grid">
                <article className="summary-card tone-neutral">
                  <div className="summary-top"><span>Total sales</span></div>
                  <strong>₹{formatMoney(salesData.total_sales)}</strong>
                  <small>{salesData.bill_count} finalized bill(s)</small>
                </article>
                <article className="summary-card tone-green">
                  <div className="summary-top"><span>Collected</span></div>
                  <strong>₹{formatMoney(salesData.total_collected)}</strong>
                  <small>Payments received</small>
                </article>
                <article className="summary-card tone-amber">
                  <div className="summary-top"><span>Credit / Due</span></div>
                  <strong>₹{formatMoney(salesData.total_balance_due)}</strong>
                  <small>{salesData.credit_pending_bills.length} bill(s) pending</small>
                </article>
                <article className="summary-card tone-neutral">
                  <div className="summary-top"><span>Discounts given</span></div>
                  <strong>₹{formatMoney(salesData.total_discount)}</strong>
                  <small>Item + bill discounts</small>
                </article>
              </div>

              <div className="sales-sub-grid">
                <div className="billing-panel">
                  <h3>Top-selling parts</h3>
                  {salesData.top_parts.length === 0 ? (
                    <p className="modal-subtitle">No sales in this period.</p>
                  ) : (
                    <div className="billing-table-wrap">
                      <table className="billing-table" style={{ minWidth: 320 }}>
                        <thead>
                          <tr>
                            <th>Part</th>
                            <th>Qty</th>
                            <th>Amount</th>
                          </tr>
                        </thead>
                        <tbody>
                          {salesData.top_parts.map((tp) => (
                            <tr key={tp.part_id}>
                              <td>
                                <strong>{tp.part_name}</strong>
                                {tp.part_number && <div className="modal-subtitle">{tp.part_number}</div>}
                              </td>
                              <td>{tp.quantity_sold}</td>
                              <td>₹{formatMoney(tp.total_amount)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="billing-panel">
                  <h3>By payment mode &amp; staff</h3>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <div>
                      <div className="modal-subtitle" style={{ marginBottom: 6 }}>Payment modes</div>
                      {salesData.payment_breakdown.map((pm) => (
                        <div key={pm.payment_mode} className="bill-total-line">
                          <span>{formatPaymentMode(pm.payment_mode)} ({pm.bill_count})</span>
                          <strong>₹{formatMoney(pm.total_amount)}</strong>
                        </div>
                      ))}
                    </div>
                    <div>
                      <div className="modal-subtitle" style={{ marginBottom: 6 }}>Staff billing</div>
                      {salesData.staff_breakdown.map((sb) => (
                        <div key={sb.username} className="bill-total-line">
                          <span>{sb.username} ({sb.bill_count})</span>
                          <strong>₹{formatMoney(sb.total_sales)}</strong>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {salesData.sold_items.length > 0 && (
                <div className="billing-panel">
                  <h3>Sold parts ledger</h3>
                  <div className="billing-table-wrap">
                    <table className="billing-table">
                      <thead>
                        <tr>
                          <th>Bill No</th>
                          <th>Part</th>
                          <th>Qty</th>
                          <th>Rate</th>
                          <th>Discount</th>
                          <th>Total</th>
                          <th>Mode</th>
                          <th>By</th>
                        </tr>
                      </thead>
                      <tbody>
                        {salesData.sold_items.map((row, idx) => (
                          <tr key={`${row.bill_id}-${idx}`}>
                            <td>{row.bill_number}</td>
                            <td>
                              <strong>{row.part_name}</strong>
                              {row.part_number && <div className="modal-subtitle">{row.part_number}</div>}
                            </td>
                            <td>{row.quantity}</td>
                            <td>₹{formatMoney(row.unit_price)}</td>
                            <td>₹{formatMoney(row.discount_amount)}</td>
                            <td><strong>₹{formatMoney(row.line_total)}</strong></td>
                            <td>{formatPaymentMode(row.payment_mode)}</td>
                            <td>{row.billed_by_username}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {previewBill && (
        <PrintPreviewModal bill={previewBill} onClose={() => setPreviewBill(null)} />
      )}

      {showSettingsModal && isOwner && (
        <ShopSettingsModal
          settings={shopSettings}
          onSave={setShopSettings}
          onClose={() => setShowSettingsModal(false)}
          onAuthError={onAuthError}
        />
      )}

      {voidTarget && (
        <div className="modal-backdrop" role="presentation" onClick={() => setVoidTarget(null)}>
          <section
            className="modal-card"
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <h2>Void bill {voidTarget.bill_number}</h2>
              <button className="icon-button" type="button" aria-label="Close" onClick={() => setVoidTarget(null)}>
                <X size={18} />
              </button>
            </div>
            <p className="modal-subtitle">
              Voiding restores sold quantities back to inventory via stock movements.
            </p>
            <form onSubmit={handleConfirmVoid} className="bill-summary-stack">
              <div className="bill-field">
                <label htmlFor="void-reason">Reason (required)</label>
                <input
                  id="void-reason"
                  required
                  value={voidReason}
                  onChange={(e) => setVoidReason(e.target.value)}
                  placeholder="e.g. Customer returned before pickup"
                />
              </div>
              <div className="modal-actions">
                <button className="button button-outline" type="button" onClick={() => setVoidTarget(null)}>
                  Cancel
                </button>
                <button className="button button-primary" type="submit" disabled={!voidReason.trim()}>
                  Confirm Void
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </main>
  );
}
