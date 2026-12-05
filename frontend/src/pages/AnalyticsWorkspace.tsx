import { useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../api/client';
import {
  useAnalyticsApi,
  type BusinessSummary,
  type CategorySummaryItem,
  type DateRange,
  type MonthlySummaryItem,
} from '../api/analytics';
import type { BusinessProfile } from '../api/businesses';

type AnalyticsData = {
  overview: BusinessSummary;
  categories: CategorySummaryItem[];
  months: MonthlySummaryItem[];
};

export function AnalyticsWorkspace({ business }: { business: BusinessProfile }) {
  const api = useAnalyticsApi();
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [startDraft, setStartDraft] = useState('');
  const [endDraft, setEndDraft] = useState('');
  const [appliedRange, setAppliedRange] = useState<DateRange>({});
  const [rangeError, setRangeError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    setData(null);

    Promise.all([
      api.getBusinessSummary(business.id, appliedRange),
      api.getCategorySummary(business.id),
      api.getMonthlySummary(business.id, appliedRange),
    ]).then(([overview, categories, monthly]) => {
      if (!active) return;
      setData({
        overview,
        categories: categories.category_summaries,
        months: monthly.monthly_summaries,
      });
    }).catch((requestError: unknown) => {
      if (!active) return;
      setError(safeAnalyticsError(requestError));
    }).finally(() => {
      if (active) setLoading(false);
    });

    return () => { active = false; };
    // The selected business and applied date bounds determine this request set.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business.id, appliedRange.start_date, appliedRange.end_date, reloadKey]);

  function applyRange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (startDraft && endDraft && startDraft > endDraft) {
      setRangeError('Start date must be on or before end date.');
      return;
    }
    setRangeError('');
    setAppliedRange({
      ...(startDraft ? { start_date: startDraft } : {}),
      ...(endDraft ? { end_date: endDraft } : {}),
    });
  }

  function clearRange() {
    setStartDraft('');
    setEndDraft('');
    setRangeError('');
    setAppliedRange({});
  }

  return (
    <section className="analytics-workspace" aria-labelledby="analytics-title">
      <div className="analytics-heading">
        <div>
          <p className="eyebrow">FINANCIAL OVERVIEW</p>
          <h2 id="analytics-title">Business analytics</h2>
        </div>
        <span>{business.business_name}</span>
      </div>

      <form className="analytics-date-filter" onSubmit={applyRange}>
        <div>
          <label htmlFor="analytics-start-date">From</label>
          <input
            id="analytics-start-date"
            type="date"
            value={startDraft}
            onChange={(event) => setStartDraft(event.target.value)}
            aria-invalid={Boolean(rangeError)}
          />
        </div>
        <div>
          <label htmlFor="analytics-end-date">To</label>
          <input
            id="analytics-end-date"
            type="date"
            value={endDraft}
            onChange={(event) => setEndDraft(event.target.value)}
            aria-invalid={Boolean(rangeError)}
          />
        </div>
        <button type="submit">Apply dates</button>
        <button className="secondary" type="button" onClick={clearRange}>Clear dates</button>
        {rangeError && <p role="alert" className="field-error analytics-range-error">{rangeError}</p>}
      </form>
      <p className="analytics-date-note">Date bounds include transactions on both selected dates. Category totals cover all transaction dates because that endpoint does not accept date filters.</p>

      {loading && <div className="workspace-card loading-panel" role="status">Loading financial analytics…</div>}
      {!loading && error && (
        <div className="workspace-card analytics-error">
          <p role="alert" className="error">{error}</p>
          <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Retry analytics</button>
        </div>
      )}
      {!loading && !error && data && (
        <>
          <section className="analytics-section" aria-labelledby="overview-title">
            <div className="analytics-section-heading">
              <div><p className="eyebrow">CASH FLOW</p><h3 id="overview-title">Financial overview</h3></div>
              <span>{data.overview.transaction_count} transactions</span>
            </div>
            <div className="metric-grid">
              <Metric label="Total income" value={data.overview.total_income} tone="income" />
              <Metric label="Total expenses" value={data.overview.total_expenses} tone="expense" />
              <Metric label="Net cash flow" value={data.overview.net_cash_flow} tone="net" />
              <Metric label="Transactions" value={String(data.overview.transaction_count)} tone="count" />
            </div>
            {data.overview.transaction_count === 0 && <p className="analytics-empty">No transactions in this date range.</p>}
          </section>

          <section className="analytics-section" aria-labelledby="category-summary-title">
            <div className="analytics-section-heading">
              <div><p className="eyebrow">SPENDING AND INCOME GROUPS</p><h3 id="category-summary-title">Category breakdown</h3></div>
            </div>
            {data.categories.length === 0 ? (
              <p className="analytics-empty">No categorized transaction totals yet.</p>
            ) : (
              <div className="category-table-wrap">
                <table className="category-table">
                  <thead><tr><th scope="col">Category</th><th scope="col">Income</th><th scope="col">Expenses</th><th scope="col">Net cash flow</th><th scope="col">Transactions</th></tr></thead>
                  <tbody>{data.categories.map((item, index) => (
                    <tr key={`${item.category}-${index}`}>
                      <th scope="row">{item.category}</th>
                      <td>{formatMoney(item.total_income)}</td>
                      <td>{formatMoney(item.total_expenses)}</td>
                      <td>{formatMoney(item.net_cash_flow)}</td>
                      <td>{item.transaction_count}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </section>

          <section className="analytics-section" aria-labelledby="monthly-trends-title">
            <div className="analytics-section-heading">
              <div><p className="eyebrow">MONTH BY MONTH</p><h3 id="monthly-trends-title">Income and expenses</h3></div>
            </div>
            {data.months.length === 0 ? (
              <p className="analytics-empty">No monthly activity in this date range.</p>
            ) : (
              <MonthlyChart months={data.months} />
            )}
          </section>
        </>
      )}
    </section>
  );
}

function Metric({ label, value, tone }: { label: string; value: string; tone: string }) {
  const count = tone === 'count';
  return (
    <article className={`metric-card ${tone}`}>
      <span>{label}</span>
      <strong>{count ? value : formatMoney(value)}</strong>
    </article>
  );
}

function MonthlyChart({ months }: { months: MonthlySummaryItem[] }) {
  const amounts = months.flatMap((item) => [decimalUnits(item.total_income), decimalUnits(item.total_expenses)]);
  const maxAmount = amounts.reduce((maximum, amount) => amount > maximum ? amount : maximum, 0n);

  return (
    <div className="monthly-chart" role="img" aria-label="Monthly income and expense comparison">
      <div className="chart-legend"><span className="income-key">Income</span><span className="expense-key">Expenses</span></div>
      {months.map((item) => (
        <div className="month-row" key={item.month}>
          <div className="month-label"><strong>{formatMonth(item.month)}</strong><span>{item.transaction_count} transactions</span></div>
          <div className="month-bars">
            <div className="bar-line" aria-label={`${item.month} income ${formatMoney(item.total_income)}`}>
              <span className="bar income-bar" style={{ width: `${displayPercent(decimalUnits(item.total_income), maxAmount)}%` }} />
              <span className="bar-value">{formatMoney(item.total_income)}</span>
            </div>
            <div className="bar-line" aria-label={`${item.month} expenses ${formatMoney(item.total_expenses)}`}>
              <span className="bar expense-bar" style={{ width: `${displayPercent(decimalUnits(item.total_expenses), maxAmount)}%` }} />
              <span className="bar-value">{formatMoney(item.total_expenses)}</span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function decimalUnits(value: string): bigint {
  const match = /^(\d+)(?:\.(\d{1,4}))?$/.exec(value);
  if (!match) return 0n;
  return BigInt(match[1]) * 10_000n + BigInt((match[2] ?? '').padEnd(4, '0'));
}

// This bounded integer conversion is only for CSS bar width; financial values stay decimal strings.
function displayPercent(value: bigint, maximum: bigint): number {
  if (maximum === 0n) return 0;
  const percent = Number((value * 100n) / maximum);
  return value > 0n ? Math.max(1, percent) : 0;
}

function formatMoney(value: string) {
  const [integer, fraction = '0000'] = value.split('.');
  return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${fraction}`;
}

function formatMonth(value: string) {
  const [year, month] = value.split('-').map(Number);
  return new Intl.DateTimeFormat(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(Date.UTC(year, month - 1, 1)));
}

function safeAnalyticsError(error: unknown) {
  if (error instanceof ApiError && error.status >= 500) {
    return 'We could not load the financial analytics. Please try again.';
  }
  return error instanceof Error ? error.message : 'We could not load the financial analytics. Please try again.';
}
