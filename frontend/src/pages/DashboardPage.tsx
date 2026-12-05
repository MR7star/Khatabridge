import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { ApiError } from '../api/client';
import {
  useBusinessApi,
  type BusinessProfile,
  type BusinessProfileCreate,
} from '../api/businesses';
import { useTransactionApi, type Transaction, type TransactionType } from '../api/transactions';
import { AnalyticsWorkspace } from './AnalyticsWorkspace';

type ProfileForm = BusinessProfileCreate;
type FormErrors = Partial<Record<keyof ProfileForm, string>>;

const emptyForm: ProfileForm = {
  business_name: '',
  owner_name: '',
  business_type: '',
  monthly_revenue: '',
};

const decimalPattern = /^(?:\d+(?:\.\d*)?|\.\d+)$/;

export function DashboardPage() {
  const auth = useAuth();
  const businessApi = useBusinessApi();
  const [businesses, setBusinesses] = useState<BusinessProfile[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState<ProfileForm>(emptyForm);
  const [formErrors, setFormErrors] = useState<FormErrors>({});
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function loadBusinesses() {
    setLoading(true);
    setLoadError('');
    try {
      const result = await businessApi.listBusinesses();
      setBusinesses(result.businesses);
      setSelectedId(result.businesses[0]?.id ?? null);
      setShowForm(result.businesses.length === 0);
    } catch (error) {
      setLoadError(safeLoadError(error));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    async function loadInitialBusinesses() {
      setLoading(true);
      try {
        const result = await businessApi.listBusinesses();
        if (!active) return;
        setBusinesses(result.businesses);
        setSelectedId(result.businesses[0]?.id ?? null);
        setShowForm(result.businesses.length === 0);
      } catch (error) {
        if (!active) return;
        setLoadError(safeLoadError(error));
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadInitialBusinesses();
    return () => {
      active = false;
    };
    // This runs once when the protected workspace mounts. It runs again after
    // sign-in because the route remounts; no profile data is persisted locally.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function validateForm(): FormErrors {
    const errors: FormErrors = {};
    if (!form.business_name.trim()) errors.business_name = 'Enter a business name.';
    if (!form.owner_name.trim()) errors.owner_name = 'Enter the owner name.';
    if (!form.business_type.trim()) errors.business_type = 'Enter a business type.';
    const revenue = form.monthly_revenue.trim();
    if (!revenue) {
      errors.monthly_revenue = 'Enter monthly revenue.';
    } else if (!decimalPattern.test(revenue)) {
      errors.monthly_revenue = 'Enter a valid nonnegative amount.';
    }
    return errors;
  }

  async function submitProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setSubmitError('');
    const errors = validateForm();
    setFormErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    const payload: ProfileForm = {
      business_name: form.business_name.trim(),
      owner_name: form.owner_name.trim(),
      business_type: form.business_type.trim(),
      monthly_revenue: form.monthly_revenue.trim(),
    };
    try {
      const result = await businessApi.createBusiness(payload);
      const nextBusinesses = [...(businesses ?? []), result.business].sort(
        (first, second) => first.id - second.id,
      );
      setBusinesses(nextBusinesses);
      setSelectedId(result.business.id);
      setShowForm(false);
      setForm(emptyForm);
      setFormErrors({});
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) {
        setSubmitError(error.message);
      } else {
        setSubmitError('We could not save the business profile. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  }

  function updateField(field: keyof ProfileForm, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
    setFormErrors((current) => ({ ...current, [field]: undefined }));
    setSubmitError('');
  }

  const selectedBusiness = businesses?.find((business) => business.id === selectedId);

  return (
    <main className="workspace-shell">
      <header className="workspace-header">
        <Link className="brand" to="/dashboard" aria-label="KhataBridge home">
          <span className="brand-mark">K</span>
          <span>KhataBridge</span>
        </Link>
        <button className="secondary" type="button" onClick={auth.logout}>
          Log out
        </button>
      </header>

      <section className="workspace-heading">
        <p className="eyebrow">BUSINESS WORKSPACE</p>
        <h1>Your business profile</h1>
        <p className="muted">Keep your business information in one secure place.</p>
      </section>

      {loading && (
        <div className="workspace-card loading-panel" role="status" aria-live="polite">
          <span className="loading-mark" aria-hidden="true" />
          <span>Loading your business profiles…</span>
        </div>
      )}

      {!loading && loadError && (
        <section className="workspace-card state-panel" aria-labelledby="load-error-title">
          <h2 id="load-error-title">Your profiles could not be loaded</h2>
          <p role="alert" className="error">{loadError}</p>
          <button type="button" onClick={() => void loadBusinesses()}>
            Try again
          </button>
        </section>
      )}

      {!loading && !loadError && businesses && (
        <div className="workspace-content">
          {businesses.length > 1 && !showForm && (
            <div className="profile-picker">
              <label htmlFor="business-picker">Choose a business profile</label>
              <select
                id="business-picker"
                value={selectedId ?? ''}
                onChange={(event) => setSelectedId(Number(event.target.value))}
              >
                {businesses.map((business) => (
                  <option key={business.id} value={business.id}>
                    {business.business_name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {!showForm && selectedBusiness && (
            <>
            <section className="workspace-card profile-card" aria-labelledby="profile-title">
              <div className="profile-card-heading">
                <div>
                  <p className="eyebrow">PROFILE DETAILS</p>
                  <h2 id="profile-title">{selectedBusiness.business_name}</h2>
                </div>
                <span className="status-pill"><span /> Profile saved</span>
              </div>
              <dl className="profile-grid">
                <div>
                  <dt>Business name</dt>
                  <dd>{selectedBusiness.business_name}</dd>
                </div>
                <div>
                  <dt>Owner name</dt>
                  <dd>{selectedBusiness.owner_name}</dd>
                </div>
                <div>
                  <dt>Business type</dt>
                  <dd>{selectedBusiness.business_type}</dd>
                </div>
                <div>
                  <dt>Monthly revenue</dt>
                  <dd>{formatRevenue(selectedBusiness.monthly_revenue)} <span>per month</span></dd>
                </div>
              </dl>
              <button
                className="secondary add-business-button"
                type="button"
                onClick={() => {
                  setShowForm(true);
                  setForm(emptyForm);
                  setFormErrors({});
                  setSubmitError('');
                }}
              >
                Add another business
              </button>
            </section>
            <AnalyticsWorkspace key={`analytics-${selectedBusiness.id}`} business={selectedBusiness} />
            <TransactionWorkspace key={`transactions-${selectedBusiness.id}`} business={selectedBusiness} />
            </>
          )}

          {showForm && (
            <section className="workspace-card form-card" aria-labelledby="create-profile-title">
              <p className="eyebrow">{businesses.length ? 'ADD A PROFILE' : 'GET STARTED'}</p>
              <h2 id="create-profile-title">
                {businesses.length ? 'Add a business profile' : 'Create your business profile'}
              </h2>
              <p className="muted">Enter a few details to set up your workspace.</p>
              <form onSubmit={submitProfile} noValidate>
                <ProfileField
                  id="business-name"
                  label="Business name"
                  value={form.business_name}
                  error={formErrors.business_name}
                  onChange={(value) => updateField('business_name', value)}
                />
                <ProfileField
                  id="owner-name"
                  label="Owner name"
                  value={form.owner_name}
                  error={formErrors.owner_name}
                  onChange={(value) => updateField('owner_name', value)}
                />
                <ProfileField
                  id="business-type"
                  label="Business type"
                  value={form.business_type}
                  error={formErrors.business_type}
                  onChange={(value) => updateField('business_type', value)}
                />
                <div className="form-field">
                  <label htmlFor="monthly-revenue">Monthly revenue</label>
                  <input
                    id="monthly-revenue"
                    type="text"
                    inputMode="decimal"
                    autoComplete="off"
                    value={form.monthly_revenue}
                    onChange={(event) => updateField('monthly_revenue', event.target.value)}
                    aria-invalid={Boolean(formErrors.monthly_revenue)}
                    aria-describedby={formErrors.monthly_revenue ? 'monthly-revenue-error' : 'monthly-revenue-hint'}
                  />
                  {formErrors.monthly_revenue ? (
                    <p className="field-error" id="monthly-revenue-error">{formErrors.monthly_revenue}</p>
                  ) : (
                    <small id="monthly-revenue-hint">Enter a nonnegative decimal amount.</small>
                  )}
                </div>
                {submitError && <p className="error" role="alert">{submitError}</p>}
                <div className="form-actions">
                  {businesses.length > 0 && (
                    <button className="secondary" type="button" onClick={() => setShowForm(false)}>
                      Cancel
                    </button>
                  )}
                  <button type="submit" disabled={submitting}>
                    {submitting ? 'Saving profile…' : 'Save business profile'}
                  </button>
                </div>
              </form>
            </section>
          )}
        </div>
      )}

      <p className="workspace-footnote">Your profile is available only to your signed-in account.</p>
    </main>
  );
}

function TransactionWorkspace({ business }: { business: BusinessProfile }) {
  const api = useTransactionApi();
  const [items, setItems] = useState<Transaction[]>([]);
  const [loadedBusinessId, setLoadedBusinessId] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [categoryInput, setCategoryInput] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [pageInfo, setPageInfo] = useState({ totalPages: 0, hasNext: false, hasPrevious: false });
  const [form, setForm] = useState({ transaction_date: todayLocal(), description: '', amount: '', transaction_type: 'income' as TransactionType, category: '' });
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    setListLoading(true);
    setListError('');
    api.listTransactions(business.id, {
      page,
      page_size: 20,
      ...(categoryFilter ? { category: categoryFilter } : {}),
    }).then((result) => {
      if (!active) return;
      setItems(result.items);
      setLoadedBusinessId(business.id);
      setPageInfo({ totalPages: result.total_pages, hasNext: result.has_next, hasPrevious: result.has_previous });
    }).catch((error: unknown) => {
      if (!active) return;
      setItems([]);
      setLoadedBusinessId(business.id);
      setListError(safeTransactionError(error, 'We could not load transactions. Please try again.'));
    }).finally(() => {
      if (active) setListLoading(false);
    });
    return () => { active = false; };
    // API function is stable for this mount's auth session; reload is driven by business, page, filter, or refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business.id, page, categoryFilter, refresh]);

  function validate() {
    if (!form.transaction_date) return 'Choose a transaction date.';
    if (!form.description.trim()) return 'Enter a description.';
    if (!/^(?:\d+(?:\.\d{0,4})?|\.\d{1,4})$/.test(form.amount.trim()) || /^0*\.?0*$/.test(form.amount.trim())) {
      return 'Enter a positive amount with up to four decimal places.';
    }
    if (form.category.length > 0 && !form.category.trim()) return 'Category cannot be blank.';
    return '';
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const validationError = validate();
    setFormError(validationError);
    if (validationError) return;
    setSaving(true);
    try {
      await api.createTransaction(business.id, {
        transaction_date: form.transaction_date,
        description: form.description.trim(),
        amount: form.amount.trim(),
        transaction_type: form.transaction_type,
        ...(form.category.trim() ? { category: form.category.trim() } : {}),
      });
      setForm({ transaction_date: todayLocal(), description: '', amount: '', transaction_type: form.transaction_type, category: '' });
      setFormError('');
      setPage(1);
      setCategoryInput('');
      setCategoryFilter('');
      setRefresh((value) => value + 1);
    } catch (error) {
      setFormError(safeTransactionError(error, 'We could not save the transaction. Please try again.'));
    } finally {
      setSaving(false);
    }
  }

  function applyCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPage(1);
    setCategoryFilter(categoryInput.trim());
  }

  const currentItems = loadedBusinessId === business.id ? items : [];
  const currentLoading = listLoading || loadedBusinessId !== business.id;

  return (
    <section className="transaction-workspace" aria-labelledby="transactions-title">
      <div className="transaction-heading">
        <div><p className="eyebrow">RECORD KEEPING</p><h2 id="transactions-title">Transactions</h2></div>
        <span className="transaction-business">{business.business_name}</span>
      </div>
      <div className="transaction-columns">
        <section className="workspace-card transaction-form-card" aria-labelledby="new-transaction-title">
          <h3 id="new-transaction-title">Add a transaction</h3>
          <form onSubmit={submit} noValidate>
            <div className="form-field"><label htmlFor="transaction-date">Date</label><input id="transaction-date" type="date" value={form.transaction_date} onChange={(event) => setForm({ ...form, transaction_date: event.target.value })} /></div>
            <div className="form-field"><label htmlFor="transaction-description">Description</label><input id="transaction-description" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} aria-invalid={Boolean(formError && !form.description.trim())} /></div>
            <div className="form-field"><label htmlFor="transaction-amount">Amount</label><input id="transaction-amount" type="text" inputMode="decimal" value={form.amount} onChange={(event) => setForm({ ...form, amount: event.target.value })} aria-describedby="transaction-amount-hint" /><small id="transaction-amount-hint">Positive amount, up to four decimal places.</small></div>
            <div className="form-field"><label htmlFor="transaction-type">Type</label><select id="transaction-type" value={form.transaction_type} onChange={(event) => setForm({ ...form, transaction_type: event.target.value as TransactionType })}><option value="income">Income</option><option value="expense">Expense</option></select></div>
            <div className="form-field"><label htmlFor="transaction-category">Category (optional)</label><input id="transaction-category" value={form.category} onChange={(event) => setForm({ ...form, category: event.target.value })} /></div>
            {formError && <p role="alert" className="error">{formError}</p>}
            <button type="submit" disabled={saving}>{saving ? 'Saving transaction…' : 'Save transaction'}</button>
          </form>
        </section>
        <section className="workspace-card transaction-history" aria-labelledby="transaction-history-title">
          <div className="history-header"><div><h3 id="transaction-history-title">Transaction history</h3><p className="muted">Newest transactions appear first.</p></div></div>
          <form className="category-filter" onSubmit={applyCategory}>
            <label htmlFor="category-filter">Filter by exact category</label>
            <div><input id="category-filter" value={categoryInput} onChange={(event) => setCategoryInput(event.target.value)} /><button type="submit">Apply</button><button className="secondary" type="button" onClick={() => { setCategoryInput(''); setCategoryFilter(''); setPage(1); }}>Clear</button></div>
          </form>
          {currentLoading && <div className="loading-panel" role="status">Loading transactions…</div>}
          {!currentLoading && listError && <div className="transaction-error"><p role="alert" className="error">{listError}</p><button type="button" onClick={() => setRefresh((value) => value + 1)}>Retry</button></div>}
          {!currentLoading && !listError && currentItems.length === 0 && <p className="transaction-empty">{categoryFilter ? 'No transactions match this category.' : 'No transactions yet. Add the first one using the form.'}</p>}
          {!currentLoading && !listError && currentItems.length > 0 && <div className="transaction-list">{currentItems.map((transaction) => <article className="transaction-row" key={transaction.id}><div className="transaction-copy"><strong>{transaction.description}</strong><span>{transaction.transaction_date}{transaction.category ? ` · ${transaction.category}` : ' · Uncategorized'}</span></div><div className={`transaction-value ${transaction.transaction_type}`}><span>{transaction.transaction_type === 'income' ? 'Income' : 'Expense'}</span><strong>{formatMoney(transaction.amount)}</strong></div></article>)}</div>}
          {!currentLoading && !listError && pageInfo.totalPages > 0 && <nav className="pagination" aria-label="Transaction pages"><button className="secondary" type="button" disabled={!pageInfo.hasPrevious} onClick={() => setPage((value) => Math.max(1, value - 1))}>Previous</button><span>Page {page} of {pageInfo.totalPages}</span><button className="secondary" type="button" disabled={!pageInfo.hasNext} onClick={() => setPage((value) => value + 1)}>Next</button></nav>}
        </section>
      </div>
    </section>
  );
}

function todayLocal() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

function formatMoney(value: string) {
  const [integer, fraction] = value.split('.');
  return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${fraction ?? '0000'}`;
}

function safeTransactionError(error: unknown, fallback: string) {
  if (error instanceof ApiError && error.status >= 500) return fallback;
  return error instanceof Error ? error.message : fallback;
}

function ProfileField({
  id,
  label,
  value,
  error,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  error?: string;
  onChange: (value: string) => void;
}) {
  const errorId = `${id}-error`;
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : undefined}
      />
      {error && <p className="field-error" id={errorId}>{error}</p>}
    </div>
  );
}

function formatRevenue(value: string) {
  const [integerPart, fractionalPart] = value.split('.');
  const groupedInteger = integerPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return fractionalPart === undefined
    ? groupedInteger
    : `${groupedInteger}.${fractionalPart}`;
}

function safeLoadError(error: unknown) {
  if (error instanceof ApiError && error.status >= 500) {
    return 'We could not load your profiles. Please try again.';
  }
  return error instanceof Error ? error.message : 'Unable to load your businesses.';
}
