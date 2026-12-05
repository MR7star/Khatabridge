import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../auth/AuthContext';
import { ProtectedRoute } from '../auth/ProtectedRoute';
import { LoginPage } from './LoginPage';
import { DashboardPage } from './DashboardPage';

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { 'Content-Type': 'application/json' },
});

const login = { access_token: 'workspace-token', token_type: 'bearer', expires_in: 120 };
const firstBusiness = {
  id: 1, business_name: 'Corner Store', owner_name: 'Mina', business_type: 'Retail', monthly_revenue: '9000.0000',
};
const secondBusiness = {
  id: 2, business_name: 'Tea Stall', owner_name: 'Ravi', business_type: 'Food', monthly_revenue: '1200.0000',
};

function transaction(id: number, overrides: Record<string, unknown> = {}) {
  return {
    id, business_id: 1, transaction_date: '2026-12-04', description: `Sale ${id}`,
    amount: '0.1000', transaction_type: 'income', category: 'Retail',
    created_at: '2026-12-04T09:30:00Z', ...overrides,
  };
}

function page(items: unknown[], values: Record<string, unknown> = {}) {
  return {
    items, page: 1, page_size: 20, total_items: items.length, total_pages: items.length ? 1 : 0,
    has_next: false, has_previous: false, ...values,
  };
}

function fallbackResponse(input: RequestInfo | URL) {
  const url = String(input);
  if (url.includes('/category-summary')) return Promise.resolve(response({ category_summaries: [] }));
  if (url.includes('/monthly-summary')) return Promise.resolve(response({ monthly_summaries: [] }));
  if (url.includes('/summary')) return Promise.resolve(response({
    total_income: '0.0000', total_expenses: '0.0000', net_cash_flow: '0.0000', transaction_count: 0,
  }));
  return Promise.resolve(response(page([])));
}

function renderApp() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<DashboardPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/login identifier/i), 'mina');
  await user.type(screen.getByLabelText(/password/i), 'safe-password');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
  expect(await screen.findByRole('heading', { name: /your business profile/i })).toBeInTheDocument();
}

function mockApp(businesses: unknown[], ...transactionResponses: Response[]) {
  const transactionQueue = [...transactionResponses];
  return vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = String(input);
    if (url.endsWith('/auth/login')) return Promise.resolve(response(login));
    if (url.endsWith('/businesses') && (init?.method ?? 'GET') === 'GET') {
      return Promise.resolve(response({ businesses }));
    }
    if (url.includes('/transactions')) {
      return Promise.resolve(transactionQueue.shift() ?? response(page([])));
    }
    return fallbackResponse(input);
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('transaction workspace', () => {
  it('shows loading and then an empty transaction state', async () => {
    let resolveTransactions!: (value: Response) => void;
    const pending = new Promise<Response>((resolve) => { resolveTransactions = resolve; });
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/auth/login')) return Promise.resolve(response(login));
      if (url.endsWith('/businesses')) return Promise.resolve(response({ businesses: [firstBusiness] }));
      if (url.includes('/transactions')) return pending;
      return fallbackResponse(input);
    });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);

    expect(await screen.findByRole('heading', { name: 'Transactions' })).toBeInTheDocument();
    expect(screen.getByText(/loading transactions/i)).toBeInTheDocument();
    await act(async () => { resolveTransactions(response(page([]))); });
    expect(await screen.findByText(/no transactions yet/i)).toBeInTheDocument();
    expect(fetch.mock.calls.filter(([url]) => String(url).includes('/transactions?'))).toHaveLength(1);
  });

  it('creates a transaction, trims text fields, preserves decimal text, and reloads history', async () => {
    const created = transaction(10, { description: 'Market stock', amount: '0.1000', category: 'Stock', transaction_type: 'expense' });
    const fetch = mockApp(
      [firstBusiness], response(page([])), response({ transaction: created }, 201), response(page([created])),
    );
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText(/no transactions yet/i);

    await user.type(screen.getByLabelText('Description'), '  Market stock  ');
    await user.type(screen.getByLabelText('Amount'), '0.1000');
    await user.selectOptions(screen.getByLabelText('Type'), 'expense');
    await user.type(screen.getByLabelText(/category \(optional\)/i), '  Stock  ');
    await user.click(screen.getByRole('button', { name: 'Save transaction' }));

    expect(await screen.findByText('Market stock')).toBeInTheDocument();
    expect(screen.getByText('0.1000')).toBeInTheDocument();
    expect(document.querySelector('.transaction-value.expense')).toBeInTheDocument();
    const [url, options] = fetch.mock.calls.find(([requestUrl, requestOptions]) =>
      String(requestUrl).endsWith('/businesses/1/transactions') && requestOptions?.method === 'POST',
    )!;
    expect(url).toMatch(/\/businesses\/1\/transactions$/);
    expect(options?.method).toBe('POST');
    expect(JSON.parse(String(options?.body))).toEqual({
      transaction_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      description: 'Market stock', amount: '0.1000', transaction_type: 'expense', category: 'Stock',
    });
    expect(JSON.parse(String(options?.body))).not.toHaveProperty('owner_id');
    const listCall = fetch.mock.calls.find(([requestUrl]) => String(requestUrl).includes('/businesses/1/transactions?'));
    expect(listCall?.[1]?.headers).toEqual({ Authorization: 'Bearer workspace-token' });
    expect(options?.headers).toEqual({
      'Content-Type': 'application/json', Authorization: 'Bearer workspace-token',
    });
  });

  it('rejects blank descriptions, zero amounts, and a supplied blank category', async () => {
    mockApp([firstBusiness], response(page([])));
    const user = userEvent.setup();
    renderApp();
    await signIn(user);

    await screen.findByLabelText('Amount');
    await user.type(screen.getByLabelText('Amount'), '0.0000');
    await user.type(screen.getByLabelText(/category \(optional\)/i), '   ');
    await user.click(screen.getByRole('button', { name: 'Save transaction' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/enter a description/i);

    await user.type(screen.getByLabelText('Description'), 'Purchase');
    await user.click(screen.getByRole('button', { name: 'Save transaction' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/positive amount/i);

    await user.clear(screen.getByLabelText('Amount'));
    await user.type(screen.getByLabelText('Amount'), '3.25');
    await user.click(screen.getByRole('button', { name: 'Save transaction' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/category cannot be blank/i);
  });

  it('filters by exact category and navigates server-paginated pages', async () => {
    const fetch = mockApp([firstBusiness],
      response(page([transaction(3, { category: null })], { total_items: 22, total_pages: 2, has_next: true })),
      response(page([transaction(3)], { total_items: 1, total_pages: 1 })),
      response(page([transaction(3)], { total_items: 22, total_pages: 2, has_next: true })),
      response(page([transaction(4, { description: 'Filtered expense', transaction_type: 'expense', amount: '25.0000' })], {
        page: 2, total_items: 22, total_pages: 2, has_next: false, has_previous: true,
      })),
    );
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    expect(await screen.findByText('Sale 3')).toBeInTheDocument();
    expect(screen.getByText(/uncategorized/i)).toBeInTheDocument();
    expect(document.querySelector('.transaction-value.income')).toBeInTheDocument();
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();

    await user.type(screen.getByLabelText(/filter by exact category/i), ' Retail ');
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes('category=Retail'))).toBe(true));
    expect(screen.getByText('Page 1 of 1')).toBeInTheDocument();

    // Clear the filter and navigate to the server's second page.
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('Filtered expense')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(document.querySelector('.transaction-value.expense')).toBeInTheDocument();
  });

  it('retries a failed history request and hides internal server details', async () => {
    let transactionAttempts = 0;
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/auth/login')) return Promise.resolve(response(login));
      if (url.endsWith('/businesses')) return Promise.resolve(response({ businesses: [firstBusiness] }));
      if (url.includes('/transactions')) {
        transactionAttempts += 1;
        return Promise.resolve(transactionAttempts === 1
          ? response({ detail: 'postgres password hidden' }, 500)
          : response(page([])));
      }
      return fallbackResponse(input);
    });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not load transactions/i);
    expect(screen.queryByText(/postgres password/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/no transactions yet/i)).toBeInTheDocument();
    expect(fetch.mock.calls.filter(([url]) => String(url).includes('/transactions?'))).toHaveLength(2);
  });

  it('shows create errors without discarding the entered transaction', async () => {
    const fetch = mockApp([firstBusiness], response(page([])), response({ detail: 'Invalid transaction' }, 422));
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await screen.findByText(/no transactions yet/i);
    await user.type(screen.getByLabelText('Description'), 'Cash sale');
    await user.type(screen.getByLabelText('Amount'), '12');
    await user.click(screen.getByRole('button', { name: 'Save transaction' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid transaction');
    expect(screen.getByLabelText('Description')).toHaveValue('Cash sale');
    expect(fetch.mock.calls.filter(([url]) => String(url).includes('/transactions'))).toHaveLength(2);
  });

  it('loads transactions for the newly selected business without retaining old rows', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/auth/login')) return Promise.resolve(response(login));
      if (url.endsWith('/businesses')) return Promise.resolve(response({ businesses: [firstBusiness, secondBusiness] }));
      if (url.includes('/businesses/1/transactions')) return Promise.resolve(response(page([transaction(1, { description: 'Corner sale' })])));
      if (url.includes('/businesses/2/transactions')) return Promise.resolve(response(page([transaction(2, { business_id: 2, description: 'Tea sale' })])));
      return fallbackResponse(input);
    });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    expect(await screen.findByText('Corner sale')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/choose a business profile/i), '2');

    expect(await screen.findByText('Tea sale')).toBeInTheDocument();
    expect(screen.queryByText('Corner sale')).not.toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => String(url).match(/\/businesses\/2\/transactions\?/))).toBe(true);
  });

  it('ignores a stale transaction response after switching businesses', async () => {
    let resolveFirstBusiness!: (value: Response) => void;
    const staleRequest = new Promise<Response>((resolve) => { resolveFirstBusiness = resolve; });
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/auth/login')) return Promise.resolve(response(login));
      if (url.endsWith('/businesses')) return Promise.resolve(response({ businesses: [firstBusiness, secondBusiness] }));
      if (url.includes('/businesses/1/transactions')) return staleRequest;
      if (url.includes('/businesses/2/transactions')) return Promise.resolve(response(page([transaction(2, { business_id: 2, description: 'Current tea sale' })])));
      return fallbackResponse(input);
    });
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    const selector = await screen.findByLabelText(/choose a business profile/i);
    await user.selectOptions(selector, '2');
    expect(await screen.findByText('Current tea sale')).toBeInTheDocument();

    await act(async () => {
      resolveFirstBusiness(response(page([transaction(1, { description: 'Stale corner sale' })])));
    });
    expect(screen.getByText('Current tea sale')).toBeInTheDocument();
    expect(screen.queryByText('Stale corner sale')).not.toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => String(url).match(/\/businesses\/1\/transactions\?/))).toBe(true);
    expect(fetch.mock.calls.some(([url]) => String(url).match(/\/businesses\/2\/transactions\?/))).toBe(true);
  });
});
