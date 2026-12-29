/**
 * Print & share helpers for Galaxy AutoParts customer bills (Task V4).
 * Formats: 58mm thermal (EXEO EX58B style), 80mm thermal, and A4 invoice.
 * NO GST / HSN / CGST / SGST / tax fields anywhere.
 */

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function formatMoney(value) {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return '0.00';
  return num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function formatBillDateTime(isoString) {
  if (!isoString) {
    return new Date().toLocaleString('en-IN', {
      dateStyle: 'medium',
      timeStyle: 'short',
    });
  }
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return String(isoString);
  return dt.toLocaleString('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

export function formatPaymentMode(mode) {
  const map = {
    cash: 'Cash',
    upi: 'UPI',
    card: 'Card',
    credit: 'Credit',
    mixed: 'Mixed',
  };
  return map[String(mode || '').toLowerCase()] || String(mode || 'Cash');
}

export function buildBillPrintHtml(bill, format = '58mm') {
  const isThermal = format === '58mm' || format === '80mm';
  const widthCss = format === '58mm' ? '54mm' : format === '80mm' ? '74mm' : '190mm';
  const pageSize = format === '58mm' ? '58mm auto' : format === '80mm' ? '80mm auto' : 'A4 portrait';
  const pageMargin = isThermal ? '2mm' : '10mm';
  const fontSize = format === '58mm' ? '10px' : format === '80mm' ? '11.5px' : '12.5px';

  const shop = bill.shop_settings || {};
  const shopName = escapeHtml(shop.shop_name || 'Galaxy AutoParts');
  const shopAddress = shop.address ? `<div class="sub">${escapeHtml(shop.address)}</div>` : '';
  const shopPhone = shop.phone ? `<div class="sub">Ph: ${escapeHtml(shop.phone)}</div>` : '';
  const footerNote = escapeHtml(shop.footer_note || 'Thank you for your business!');
  const billNo = escapeHtml(bill.bill_number || 'DRAFT PREVIEW');
  const billDate = escapeHtml(formatBillDateTime(bill.finalized_at || bill.created_at));
  const statusBanner =
    bill.status === 'void'
      ? '<div class="void-banner">VOID / CANCELLED BILL</div>'
      : bill.status === 'draft'
        ? '<div class="draft-banner">PREVIEW — NOT FINALIZED</div>'
        : '';

  const customerLines = [];
  if (bill.customer_name) customerLines.push(`<div><strong>Customer:</strong> ${escapeHtml(bill.customer_name)}</div>`);
  if (bill.customer_phone) customerLines.push(`<div><strong>Phone:</strong> ${escapeHtml(bill.customer_phone)}</div>`);
  if (bill.vehicle_number) customerLines.push(`<div><strong>Vehicle:</strong> ${escapeHtml(bill.vehicle_number)}</div>`);

  const items = Array.isArray(bill.items) ? bill.items : [];
  const itemsMarkup = isThermal
    ? items
        .map((item, idx) => {
          const name = escapeHtml(item.part_name_snapshot || item.part_name || 'Part');
          const pno = item.part_number_snapshot || item.part_number;
          const discAmt = Number(item.discount_amount ?? 0);
          const discLabel =
            discAmt > 0
              ? item.discount_type === 'percent'
                ? ` -${Number(item.discount_value)}% (₹${formatMoney(discAmt)})`
                : ` -₹${formatMoney(discAmt)}`
              : '';
          return `
            <div class="t-item">
              <div class="t-item-name">${idx + 1}. ${name}</div>
              ${pno ? `<div class="t-item-meta">Part No: ${escapeHtml(pno)}</div>` : ''}
              <div class="t-item-row">
                <span>${item.quantity} × ₹${formatMoney(item.unit_price)}${escapeHtml(discLabel)}</span>
                <strong>₹${formatMoney(item.line_total)}</strong>
              </div>
            </div>
          `;
        })
        .join('')
    : `
      <table class="a4-table">
        <thead>
          <tr>
            <th>#</th>
            <th>Part Name</th>
            <th>Part No</th>
            <th class="num">Qty</th>
            <th class="num">Rate</th>
            <th class="num">Discount</th>
            <th class="num">Amount</th>
          </tr>
        </thead>
        <tbody>
          ${items
            .map((item, idx) => {
              const discAmt = Number(item.discount_amount ?? 0);
              const discText =
                discAmt > 0
                  ? item.discount_type === 'percent'
                    ? `${Number(item.discount_value)}% (₹${formatMoney(discAmt)})`
                    : `₹${formatMoney(discAmt)}`
                  : '—';
              return `
                <tr>
                  <td>${idx + 1}</td>
                  <td>${escapeHtml(item.part_name_snapshot || item.part_name || 'Part')}</td>
                  <td class="mono">${escapeHtml(item.part_number_snapshot || item.part_number || '—')}</td>
                  <td class="num">${item.quantity}</td>
                  <td class="num">₹${formatMoney(item.unit_price)}</td>
                  <td class="num">${escapeHtml(discText)}</td>
                  <td class="num"><strong>₹${formatMoney(item.line_total)}</strong></td>
                </tr>
              `;
            })
            .join('')}
        </tbody>
      </table>
    `;

  const totalDiscount = Number(bill.total_discount ?? 0);
  const roundOff = Number(bill.round_off_amount ?? 0);
  const balanceDue = Number(bill.balance_due ?? 0);

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Bill ${billNo} — ${shopName}</title>
  <style>
    @page { size: ${pageSize}; margin: ${pageMargin}; }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: ${isThermal ? '6px' : '16px'};
      background: #fff;
      color: #000;
      font-family: ${isThermal ? "'Courier New', ui-monospace, monospace" : "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"};
      font-size: ${fontSize};
      line-height: 1.35;
    }
    .sheet {
      width: 100%;
      max-width: ${widthCss};
      margin: 0 auto;
    }
    .header {
      text-align: center;
      padding-bottom: 8px;
      border-bottom: 1px dashed #000;
    }
    .shop-name {
      font-size: ${format === '58mm' ? '14px' : format === '80mm' ? '16px' : '22px'};
      font-weight: 800;
      letter-spacing: 0.02em;
    }
    .sub { margin-top: 2px; font-size: 0.92em; }
    .meta {
      padding: 6px 0;
      border-bottom: 1px dashed #000;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 4px 12px;
    }
    .void-banner, .draft-banner {
      margin: 6px 0;
      padding: 4px 6px;
      text-align: center;
      font-weight: 800;
      border: 1.5px solid #000;
    }
    .t-item {
      padding: 5px 0;
      border-bottom: 1px dotted #666;
    }
    .t-item-name { font-weight: 700; word-break: break-word; }
    .t-item-meta { font-size: 0.88em; }
    .t-item-row {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      margin-top: 2px;
    }
    .a4-table {
      width: 100%;
      border-collapse: collapse;
      margin: 12px 0;
    }
    .a4-table th, .a4-table td {
      border: 1px solid #222;
      padding: 6px 8px;
      text-align: left;
      vertical-align: top;
    }
    .a4-table th { background: #f2f2f2; font-weight: 700; }
    .num { text-align: right !important; white-space: nowrap; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
    .totals {
      margin-top: 8px;
      padding-top: 6px;
      border-top: 1px dashed #000;
    }
    .total-row {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      padding: 2px 0;
    }
    .grand {
      font-size: ${format === '58mm' ? '13px' : '15px'};
      font-weight: 800;
      border-top: 1px solid #000;
      border-bottom: 1px solid #000;
      padding: 5px 0;
      margin: 4px 0;
    }
    .footer {
      margin-top: 10px;
      padding-top: 6px;
      border-top: 1px dashed #000;
      text-align: center;
      font-size: 0.92em;
    }
    @media print {
      body { padding: 0; }
      .sheet { max-width: ${widthCss}; }
    }
  </style>
</head>
<body>
  <div class="sheet">
    <div class="header">
      <div class="shop-name">${shopName}</div>
      ${shopAddress}
      ${shopPhone}
    </div>
    ${statusBanner}
    <div class="meta">
      <div><strong>Bill No:</strong> ${billNo}</div>
      <div><strong>Date:</strong> ${billDate}</div>
      ${customerLines.join('')}
    </div>
    <div class="items">${itemsMarkup}</div>
    <div class="totals">
      <div class="total-row"><span>Subtotal</span><span>₹${formatMoney(bill.subtotal)}</span></div>
      ${totalDiscount > 0 ? `<div class="total-row"><span>Discount</span><span>-₹${formatMoney(totalDiscount)}</span></div>` : ''}
      ${roundOff !== 0 ? `<div class="total-row"><span>Round Off</span><span>${roundOff > 0 ? '+' : ''}₹${formatMoney(roundOff)}</span></div>` : ''}
      <div class="total-row grand"><span>GRAND TOTAL</span><span>₹${formatMoney(bill.grand_total)}</span></div>
      <div class="total-row"><span>Payment Mode</span><span>${escapeHtml(formatPaymentMode(bill.payment_mode))}</span></div>
      ${bill.payment_details ? `<div class="total-row"><span>Details</span><span>${escapeHtml(bill.payment_details)}</span></div>` : ''}
      <div class="total-row"><span>Amount Paid</span><span>₹${formatMoney(bill.amount_paid)}</span></div>
      ${balanceDue > 0 ? `<div class="total-row"><strong>Balance Due</strong><strong>₹${formatMoney(balanceDue)}</strong></div>` : ''}
    </div>
    ${bill.notes ? `<div class="sub" style="margin-top:6px;"><strong>Note:</strong> ${escapeHtml(bill.notes)}</div>` : ''}
    <div class="footer">
      <div>${footerNote}</div>
      <div class="sub" style="margin-top:3px;">Simple Cash/Credit Bill</div>
    </div>
  </div>
</body>
</html>`;
}

export function openPrintWindow(bill, format = '58mm') {
  const html = buildBillPrintHtml(bill, format);
  const win = window.open('', '_blank', 'width=480,height=720');
  if (!win) {
    return false;
  }
  win.document.open();
  win.document.write(html);
  win.document.close();
  win.focus();
  setTimeout(() => {
    try {
      win.print();
    } catch {
      // User can print manually from opened window
    }
  }, 250);
  return true;
}

export function downloadBillHtml(bill, format = '58mm') {
  const html = buildBillPrintHtml(bill, format);
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeNo = String(bill.bill_number || `draft-${bill.id || 'preview'}`).replace(/[^a-zA-Z0-9_-]/g, '_');
  a.href = url;
  a.download = `bill-${safeNo}-${format}.html`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function buildBillShareText(bill) {
  const shop = bill.shop_settings || {};
  const lines = [
    shop.shop_name || 'Galaxy AutoParts',
    ...(shop.address ? [shop.address] : []),
    ...(shop.phone ? [`Ph: ${shop.phone}`] : []),
    '------------------------',
    `Bill No: ${bill.bill_number || 'DRAFT'}`,
    `Date: ${formatBillDateTime(bill.finalized_at || bill.created_at)}`,
  ];
  if (bill.customer_name) lines.push(`Customer: ${bill.customer_name}`);
  if (bill.customer_phone) lines.push(`Phone: ${bill.customer_phone}`);
  lines.push('------------------------');
  for (const item of bill.items || []) {
    const name = item.part_name_snapshot || item.part_name || 'Part';
    lines.push(`${name} (${item.quantity} x Rs.${formatMoney(item.unit_price)}) = Rs.${formatMoney(item.line_total)}`);
  }
  lines.push('------------------------');
  if (Number(bill.total_discount ?? 0) > 0) {
    lines.push(`Discount: -Rs.${formatMoney(bill.total_discount)}`);
  }
  lines.push(`GRAND TOTAL: Rs.${formatMoney(bill.grand_total)}`);
  lines.push(`Paid (${formatPaymentMode(bill.payment_mode)}): Rs.${formatMoney(bill.amount_paid)}`);
  if (Number(bill.balance_due ?? 0) > 0) {
    lines.push(`Balance Due: Rs.${formatMoney(bill.balance_due)}`);
  }
  lines.push(shop.footer_note || 'Thank you for your business!');
  return lines.join('\n');
}
