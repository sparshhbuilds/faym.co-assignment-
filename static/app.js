const API = '';  // same origin

// ── state ──

let activeUserId = null;
let dashboardData = null;


// ── api helper ──

async function api(method, path, body = null) {
    const opts = {
        method,
        headers: { 'Content-Type': 'application/json' },
    };
    if (body) opts.body = JSON.stringify(body);

    const res = await fetch(API + path, opts);
    const data = await res.json();

    if (!res.ok) {
        const msg = data.detail || JSON.stringify(data);
        throw new Error(msg);
    }
    return data;
}


// ── toast ──

function toast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);

    setTimeout(() => {
        el.style.animation = 'fadeOut 0.3s ease forwards';
        setTimeout(() => el.remove(), 300);
    }, 3500);
}


// ── modals ──

function openModal(id) {
    // if opening reconcile modal, populate the pending sales
    if (id === 'reconcileModal') populateReconcileList();
    if (id === 'withdrawModal') {
        document.getElementById('withdrawBalance').textContent =
            dashboardData ? `Rs.${dashboardData.withdrawable_balance}` : '--';
    }
    document.getElementById(id).classList.add('active');
}

function closeModal(id) {
    document.getElementById(id).classList.remove('active');
}

// close modals on overlay click
document.querySelectorAll('.modal-overlay').forEach(overlay => {
    overlay.addEventListener('click', e => {
        if (e.target === overlay) overlay.classList.remove('active');
    });
});


// ── user management ──

async function loadUsers() {
    // we don't have a list-users endpoint, so we'll track them locally
    // in a real app you'd have GET /users
    const stored = localStorage.getItem('payout_users');
    return stored ? JSON.parse(stored) : [];
}

function saveUsers(users) {
    localStorage.setItem('payout_users', JSON.stringify(users));
}

async function refreshUserDropdown() {
    const users = await loadUsers();
    const select = document.getElementById('activeUser');
    const current = select.value;

    select.innerHTML = '<option value="">-- select --</option>';
    users.forEach(u => {
        const opt = document.createElement('option');
        opt.value = u.id;
        opt.textContent = `${u.name} (${u.id})`;
        select.appendChild(opt);
    });

    // restore selection
    if (current && users.find(u => u.id === current)) {
        select.value = current;
    }
}

async function createUser() {
    const id = document.getElementById('newUserId').value.trim();
    const name = document.getElementById('newUserName').value.trim();

    if (!id || !name) {
        toast('fill in both fields', 'error');
        return;
    }

    try {
        await api('POST', '/users', { id, name });

        // save to local list
        const users = await loadUsers();
        users.push({ id, name });
        saveUsers(users);

        await refreshUserDropdown();
        document.getElementById('activeUser').value = id;
        await switchUser();

        closeModal('createUserModal');
        document.getElementById('newUserId').value = '';
        document.getElementById('newUserName').value = '';
        toast(`user "${id}" created`, 'success');
    } catch (e) {
        toast(e.message, 'error');
    }
}

async function switchUser() {
    const select = document.getElementById('activeUser');
    activeUserId = select.value || null;

    if (activeUserId) {
        document.getElementById('emptyState').style.display = 'none';
        document.getElementById('statsRow').style.display = 'grid';
        document.getElementById('actionBar').style.display = 'flex';
        document.getElementById('mainGrid').style.display = 'grid';
        await refreshDashboard();
    } else {
        document.getElementById('emptyState').style.display = 'flex';
        document.getElementById('statsRow').style.display = 'none';
        document.getElementById('actionBar').style.display = 'none';
        document.getElementById('mainGrid').style.display = 'none';
    }
}


// ── dashboard ──

async function refreshDashboard() {
    if (!activeUserId) return;

    try {
        dashboardData = await api('GET', `/dashboard/${activeUserId}`);
    } catch (e) {
        toast(e.message, 'error');
        return;
    }

    const d = dashboardData;

    // stats
    document.getElementById('statBalance').textContent = `Rs.${d.withdrawable_balance.toFixed(2)}`;
    document.getElementById('statPending').textContent = `Rs.${d.total_pending_earnings.toFixed(2)}`;
    document.getElementById('statAdvance').textContent = `Rs.${d.total_advance_paid.toFixed(2)}`;

    // sales table
    renderSalesTable(d.sales);

    // payouts table
    renderPayoutsTable(d.payouts);

    // ledger table
    renderLedgerTable(d.ledger);
}

function renderSalesTable(sales) {
    const body = document.getElementById('salesBody');
    const empty = document.getElementById('salesEmpty');
    const count = document.getElementById('salesCount');

    count.textContent = sales.length;
    body.innerHTML = '';

    if (sales.length === 0) {
        empty.style.display = 'block';
        return;
    }
    empty.style.display = 'none';

    sales.forEach(s => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td>${s.id}</td>
            <td>${s.brand}</td>
            <td>Rs.${s.earning.toFixed(2)}</td>
            <td>Rs.${s.advance_paid_amount.toFixed(2)}</td>
            <td><span class="status status-${s.status}">${s.status}</span></td>
        `;
        body.appendChild(tr);
    });
}

function renderPayoutsTable(payouts) {
    const body = document.getElementById('payoutsBody');
    const empty = document.getElementById('payoutsEmpty');
    const count = document.getElementById('payoutsCount');

    count.textContent = payouts.length;
    body.innerHTML = '';

    if (payouts.length === 0) {
        empty.style.display = 'block';
        return;
    }
    empty.style.display = 'none';

    payouts.forEach(p => {
        const tr = document.createElement('tr');
        const actionCell = p.status === 'pending'
            ? `<td>
                <button class="btn btn-success-sm" onclick="markPayout(${p.id}, 'completed')">Complete</button>
                <button class="btn btn-danger-sm" onclick="markPayout(${p.id}, 'failed')">Fail</button>
               </td>`
            : `<td style="color: var(--text-muted);">--</td>`;

        tr.innerHTML = `
            <td>${p.id}</td>
            <td>Rs.${p.amount.toFixed(2)}</td>
            <td><span class="status status-${p.status}">${p.status}</span></td>
            ${actionCell}
        `;
        body.appendChild(tr);
    });
}

function renderLedgerTable(ledger) {
    const body = document.getElementById('ledgerBody');
    const empty = document.getElementById('ledgerEmpty');
    const count = document.getElementById('ledgerCount');

    count.textContent = ledger.length;
    body.innerHTML = '';

    if (ledger.length === 0) {
        empty.style.display = 'block';
        return;
    }
    empty.style.display = 'none';

    ledger.forEach(e => {
        const tr = document.createElement('tr');
        const amtClass = e.amount >= 0 ? 'amount-positive' : 'amount-negative';
        const sign = e.amount >= 0 ? '+' : '';
        const time = new Date(e.created_at + 'Z').toLocaleString('en-IN', {
            day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: true,
        });

        tr.innerHTML = `
            <td>${e.id}</td>
            <td>${formatEntryType(e.entry_type)}</td>
            <td class="${amtClass}">${sign}Rs.${e.amount.toFixed(2)}</td>
            <td>${e.description || '--'}</td>
            <td style="color: var(--text-muted);">${time}</td>
        `;
        body.appendChild(tr);
    });
}

function formatEntryType(type) {
    const map = {
        'advance_payout': 'Advance Payout',
        'final_approval': 'Approval Credit',
        'rejection_clawback': 'Rejection Clawback',
        'withdrawal_debit': 'Withdrawal',
        'withdrawal_refund': 'Refund',
    };
    return map[type] || type;
}


// ── sales ──

async function createSale() {
    if (!activeUserId) return;

    const brand = document.getElementById('saleBrand').value;
    const earning = parseFloat(document.getElementById('saleEarning').value);

    if (!earning || earning <= 0) {
        toast('enter a valid earning amount', 'error');
        return;
    }

    try {
        await api('POST', '/sales', {
            user_id: activeUserId,
            brand,
            earning,
        });
        closeModal('createSaleModal');
        document.getElementById('saleEarning').value = '';
        toast(`sale added — Rs.${earning} (${brand})`, 'success');
        await refreshDashboard();
    } catch (e) {
        toast(e.message, 'error');
    }
}


// ── advance payouts ──

async function runAdvancePayouts() {
    if (!activeUserId) return;

    try {
        const entries = await api('POST', `/advance-payouts?user_id=${activeUserId}`);
        if (entries.length === 0) {
            toast('no eligible sales for advance payout', 'info');
        } else {
            const total = entries.reduce((sum, e) => sum + e.amount, 0);
            toast(`advance paid: Rs.${total.toFixed(2)} across ${entries.length} sale(s)`, 'success');
        }
        await refreshDashboard();
    } catch (e) {
        toast(e.message, 'error');
    }
}


// ── reconciliation ──

function populateReconcileList() {
    const container = document.getElementById('reconcileList');
    container.innerHTML = '';

    if (!dashboardData) return;

    const pending = dashboardData.sales.filter(s => s.status === 'pending');

    if (pending.length === 0) {
        container.innerHTML = '<p class="reconcile-no-pending">No pending sales to reconcile</p>';
        return;
    }

    pending.forEach(s => {
        const item = document.createElement('div');
        item.className = 'reconcile-item';
        item.innerHTML = `
            <div class="reconcile-item-info">
                <span>Sale #${s.id} — ${s.brand}</span>
                <span>Rs.${s.earning.toFixed(2)} (advance: Rs.${s.advance_paid_amount.toFixed(2)})</span>
            </div>
            <div class="reconcile-actions">
                <select id="reconcile-${s.id}">
                    <option value="">skip</option>
                    <option value="approved">Approve</option>
                    <option value="rejected">Reject</option>
                </select>
            </div>
        `;
        container.appendChild(item);
    });
}

async function submitReconciliation() {
    if (!dashboardData) return;

    const pending = dashboardData.sales.filter(s => s.status === 'pending');
    const items = [];

    pending.forEach(s => {
        const select = document.getElementById(`reconcile-${s.id}`);
        if (select && select.value) {
            items.push({ sale_id: s.id, status: select.value });
        }
    });

    if (items.length === 0) {
        toast('select at least one sale to reconcile', 'error');
        return;
    }

    try {
        await api('POST', '/reconcile', { sales: items });
        closeModal('reconcileModal');
        toast(`reconciled ${items.length} sale(s)`, 'success');
        await refreshDashboard();
    } catch (e) {
        toast(e.message, 'error');
    }
}


// ── withdrawals ──

async function submitWithdrawal() {
    if (!activeUserId) return;

    const amount = parseFloat(document.getElementById('withdrawAmount').value);
    if (!amount || amount <= 0) {
        toast('enter a valid amount', 'error');
        return;
    }

    try {
        await api('POST', '/withdrawals', { user_id: activeUserId, amount });
        closeModal('withdrawModal');
        document.getElementById('withdrawAmount').value = '';
        toast(`withdrawal of Rs.${amount.toFixed(2)} requested`, 'success');
        await refreshDashboard();
    } catch (e) {
        toast(e.message, 'error');
    }
}

async function markPayout(payoutId, status) {
    try {
        await api('POST', `/payouts/${payoutId}/status`, { status });
        const label = status === 'completed' ? 'completed' : 'marked as failed — balance refunded';
        toast(`payout #${payoutId} ${label}`, status === 'completed' ? 'success' : 'error');
        await refreshDashboard();
    } catch (e) {
        toast(e.message, 'error');
    }
}


// ── init ──

(async function init() {
    await refreshUserDropdown();
})();
