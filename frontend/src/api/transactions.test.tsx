import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from '../auth/AuthContext';
import { ProtectedRoute } from '../auth/ProtectedRoute';
import { LoginPage } from '../pages/LoginPage';
import { useTransactionApi } from './transactions';

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { 'Content-Type': 'application/json' },
});

const transactionsPage = {
  items: [], page: 1, page_size: 20, total_items: 0, total_pages: 0,
  has_next: false, has_previous: false,
};

function TransactionApiPanel() {
  const api = useTransactionApi();
  return (
    <main>
      <h1>Transaction API</h1>
      <button onClick={() => { void api.listTransactions(42, { page: 2, page_size: 20, category: 'Retail' }).catch(() => undefined); }}>
        List transactions
      </button>
      <button onClick={() => void api.createTransaction(42, {
        transaction_date: '2026-12-04', description: 'Stock purchase', amount: '0.1000',
        transaction_type: 'expense', category: 'Retail',
      })}>
        Create transaction
      </button>
    </main>
  );
}

function AuthSnapshot() {
  const { token } = useAuth();
  return <output data-testid="auth-token">{token ?? 'cleared'}</output>;
}

function renderApp() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/login']}>
        <AuthSnapshot />
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<TransactionApiPanel />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/login identifier/i), 'owner');
  await user.type(screen.getByLabelText(/password/i), 'long-password');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
  expect(await screen.findByRole('heading', { name: 'Transaction API' })).toBeInTheDocument();
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('transaction API', () => {
  it('lists a page with exact category and attaches the in-memory bearer token', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(response({ access_token: 'tx-token', token_type: 'bearer', expires_in: 60 }))
      .mockResolvedValueOnce(response(transactionsPage));
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole('button', { name: 'List transactions' }));

    expect(fetch).toHaveBeenNthCalledWith(2,
      expect.stringMatching(/\/businesses\/42\/transactions\?page=2&page_size=20&category=Retail$/),
      expect.objectContaining({ headers: { Authorization: 'Bearer tx-token' } }),
    );
  });

  it('creates a transaction using the decimal string request amount', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(response({ access_token: 'tx-token', token_type: 'bearer', expires_in: 60 }))
      .mockResolvedValueOnce(response({ transaction: { id: 5 } }, 201));
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole('button', { name: 'Create transaction' }));

    const [url, options] = fetch.mock.calls[1];
    expect(url).toMatch(/\/businesses\/42\/transactions$/);
    expect(options?.method).toBe('POST');
    expect(options?.headers).toEqual({
      'Content-Type': 'application/json',
      Authorization: 'Bearer tx-token',
    });
    expect(JSON.parse(String(options?.body))).toEqual({
      transaction_date: '2026-12-04',
      description: 'Stock purchase',
      amount: '0.1000',
      transaction_type: 'expense',
      category: 'Retail',
    });
    expect(JSON.parse(String(options?.body))).not.toHaveProperty('owner_id');
  });

  it('clears authentication when a protected transaction request returns 401', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(response({ access_token: 'tx-token', token_type: 'bearer', expires_in: 60 }))
      .mockResolvedValueOnce(response({ detail: 'Could not validate credentials' }, 401));
    const user = userEvent.setup();
    renderApp();
    await signIn(user);
    await user.click(screen.getByRole('button', { name: 'List transactions' }));

    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeInTheDocument();
    expect(await screen.findByTestId('auth-token')).toHaveTextContent('cleared');
  });
});
