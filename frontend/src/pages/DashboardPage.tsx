import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { ApiError } from '../api/client';
import {
  useBusinessApi,
  type BusinessProfile,
  type BusinessProfileCreate,
} from '../api/businesses';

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
