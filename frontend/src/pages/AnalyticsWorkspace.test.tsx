import { useEffect, useState } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from '../auth/AuthContext';
import { AnalyticsWorkspace } from './AnalyticsWorkspace';

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { 'Content-Type': 'application/json' },
});

const business = (id: number, name = `Business ${id}`) => ({
  id, business_name: name, owner_name: 'Owner', business_type: 'Retail', monthly_revenue: '0.0000',
});

const overview = {
  total_income: '123456.3000', total_expenses: '23456.1000',
  net_cash_flow: '100000.2000', transaction_count: 8,
};
const categories = {
  category_summaries: [
    { category: 'Retail', total_income: '0.3000', total_expenses: '0.1000', net_cash_flow: '0.2000', transaction_count: 3 },
    { category: 'Uncategorized', total_income: '10.0000', total_expenses: '4.0000', net_cash_flow: '6.0000', transaction_count: 2 },
  ],
};
const monthly = {
  monthly_summaries: [
    { month: '2026-01', total_income: '0.3000', total_expenses: '0.1000', net_cash_flow: '0.2000', transaction_count: 2 },
    { month: '2026-02', total_income: '100.0000', total_expenses: '20.0000', net_cash_flow: '80.0000', transaction_count: 4 },
  ],
};

function defaultResponse(url: string, selectedId = 5) {
  if (url.includes('/category-summary')) return response(categories);
  if (url.includes('/monthly-summary')) return response(monthly);
  const amount = selectedId === 5 ? overview : {
    total_income: '222.0000', total_expenses: '20.0000', net_cash_flow: '202.0000', transaction_count: 1,
  };
  return response(amount);
}

function AnalyticsHarness() {
  const auth = useAuth();
  const [businessId, setBusinessId] = useState(5);
  useEffect(() => {
    auth.loginWith({ access_token: 'analytics-test-token', token_type: 'bearer', expires_in: 120 });
    // Test-only provider setup; requests still pass through the real protected API hook.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return auth.authenticated ? (
    <>
      <label htmlFor="test-business">Selected business</label>
      <select id="test-business" value={businessId} onChange={(event) => setBusinessId(Number(event.target.value))}>
        <option value={5}>Business 5</option><option value={6}>Business 6</option>
      </select>
      <AnalyticsWorkspace key={businessId} business={business(businessId)} />
    </>
  ) : <p role="status">Preparing authenticated test session</p>;
}

function renderWorkspace() {
  return render(<AuthProvider><MemoryRouter><AnalyticsHarness /></MemoryRouter></AuthProvider>);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('dashboard analytics workspace', () => {
  it('renders overview, category totals, monthly trends, and exact decimal strings', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) =>
      Promise.resolve(defaultResponse(String(input))),
    );
    renderWorkspace();

    expect(await screen.findByText('123,456.3000')).toBeInTheDocument();
    expect(screen.getByText('23,456.1000')).toBeInTheDocument();
    expect(screen.getByText('100,000.2000')).toBeInTheDocument();
    expect(screen.getByText('8 transactions')).toBeInTheDocument();
    expect(screen.getByText('Retail')).toBeInTheDocument();
    expect(screen.getByText('Uncategorized')).toBeInTheDocument();
    expect(screen.getAllByText('0.3000')).toHaveLength(2);
    expect(screen.getByText('Jan 2026')).toBeInTheDocument();
    expect(screen.getByText('Feb 2026')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /monthly income and expense comparison/i })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(fetch.mock.calls.every(([, options]) => new Headers(options?.headers).get('Authorization') === 'Bearer analytics-test-token')).toBe(true);
  });

  it('applies inclusive ISO date bounds to the supported summaries and clears them', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) =>
      Promise.resolve(defaultResponse(String(input))),
    );
    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText('123,456.3000');

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-02-01' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-02-28' } });
    await user.click(screen.getByRole('button', { name: 'Apply dates' }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(6));
    const rangeRequests = fetch.mock.calls.slice(3).map(([url]) => String(url));
    expect(rangeRequests[0]).toContain('start_date=2026-02-01&end_date=2026-02-28');
    expect(rangeRequests[1]).toMatch(/category-summary$/);
    expect(rangeRequests[2]).toContain('start_date=2026-02-01&end_date=2026-02-28');

    await user.click(screen.getByRole('button', { name: 'Clear dates' }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(9));
    expect(fetch.mock.calls[6][0]).toMatch(/\/summary$/);
    expect(fetch.mock.calls[8][0]).toMatch(/\/monthly-summary$/);
  });

  it('rejects reversed date ranges without issuing filtered requests', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) =>
      Promise.resolve(defaultResponse(String(input))),
    );
    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText('123,456.3000');
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-03-01' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-02-28' } });
    await user.click(screen.getByRole('button', { name: 'Apply dates' }));

    expect(screen.getByRole('alert')).toHaveTextContent(/start date must be on or before end date/i);
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it('shows zero totals and empty category/month states for an empty period', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/category-summary')) return Promise.resolve(response({ category_summaries: [] }));
      if (url.includes('/monthly-summary')) return Promise.resolve(response({ monthly_summaries: [] }));
      return Promise.resolve(response({ total_income: '0.0000', total_expenses: '0.0000', net_cash_flow: '0.0000', transaction_count: 0 }));
    });
    renderWorkspace();

    expect(await screen.findAllByText('0.0000')).toHaveLength(3);
    expect(screen.getByText(/no transactions in this date range/i)).toBeInTheDocument();
    expect(screen.getByText(/no categorized transaction totals yet/i)).toBeInTheDocument();
    expect(screen.getByText(/no monthly activity in this date range/i)).toBeInTheDocument();
  });

  it('shows a safe API error and retries the analytics requests', async () => {
    let first = true;
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/summary') && first) {
        first = false;
        return Promise.resolve(response({ detail: 'database password leaked internally' }, 500));
      }
      return Promise.resolve(defaultResponse(url));
    });
    const user = userEvent.setup();
    renderWorkspace();
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not load the financial analytics/i);
    expect(screen.queryByText(/database password/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry analytics' }));
    expect(await screen.findByText('123,456.3000')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(6);
  });

  it('reloads for a switched business and ignores an earlier business response', async () => {
    let resolveOldSummary!: (value: Response) => void;
    const oldSummary = new Promise<Response>((resolve) => { resolveOldSummary = resolve; });
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/businesses/5/summary')) return oldSummary;
      if (url.includes('/businesses/6/summary')) return Promise.resolve(response({
        total_income: '222.0000', total_expenses: '20.0000', net_cash_flow: '202.0000', transaction_count: 1,
      }));
      return Promise.resolve(defaultResponse(url, url.includes('/businesses/6/') ? 6 : 5));
    });
    const user = userEvent.setup();
    renderWorkspace();

    await user.selectOptions(screen.getByLabelText('Selected business'), '6');
    expect(await screen.findByText('222.0000')).toBeInTheDocument();
    await act(async () => {
      resolveOldSummary(response(overview));
    });
    expect(screen.getAllByText('Business 6').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('123,456.3000')).not.toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/businesses/6/summary'))).toBe(true);
  });
});
