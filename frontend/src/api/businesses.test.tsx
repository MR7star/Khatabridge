import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useBusinessApi } from './businesses';
import { AuthProvider, useAuth } from '../auth/AuthContext';
import { ProtectedRoute } from '../auth/ProtectedRoute';
import { LoginPage } from '../pages/LoginPage';

const ok = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const loginResponse = {
  access_token: 'business-api-token',
  token_type: 'bearer' as const,
  expires_in: 60,
};

const profile = {
  id: 12,
  business_name: 'Example Store',
  owner_name: 'Example Owner',
  business_type: 'Retail',
  monthly_revenue: '25000.0000',
};

function BusinessApiPanel() {
  const api = useBusinessApi();
  const [result, setResult] = useState('');
  const [error, setError] = useState('');

  async function run(request: () => Promise<unknown>) {
    setError('');
    try {
      setResult(JSON.stringify(await request()));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'failed');
    }
  }

  return (
    <section>
      <h1>Protected business tools</h1>
      <button onClick={() => void run(api.listBusinesses)}>List businesses</button>
      <button
        onClick={() =>
          void run(() =>
            api.createBusiness({
              business_name: 'Example Store',
              owner_name: 'Example Owner',
              business_type: 'Retail',
              monthly_revenue: '25000.0000',
            }),
          )
        }
      >
        Create business
      </button>
      <button onClick={() => void run(() => api.getBusiness(12))}>
        Get business
      </button>
      <output data-testid="business-result">{result}</output>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

function AuthState() {
  const { token } = useAuth();
  return <output data-testid="auth-token">{token ?? 'cleared'}</output>;
}

function renderBusinessApp() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/login']}>
        <AuthState />
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<BusinessApiPanel />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

async function signInAndOpenBusinessTools(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/login identifier/i), 'owner');
  await user.type(screen.getByLabelText(/password/i), 'long-password');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
  expect(
    await screen.findByRole('heading', { name: /protected business tools/i }),
  ).toBeInTheDocument();
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('business API', () => {
  it('lists profiles with the bearer token and preserves revenue strings', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(ok(loginResponse))
      .mockResolvedValueOnce(ok({ businesses: [profile] }));
    const user = userEvent.setup();
    renderBusinessApp();

    await signInAndOpenBusinessTools(user);
    await user.click(screen.getByRole('button', { name: /list businesses/i }));

    expect(await screen.findByTestId('business-result')).toHaveTextContent(
      '"monthly_revenue":"25000.0000"',
    );
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/\/businesses$/),
      expect.objectContaining({ headers: { Authorization: 'Bearer business-api-token' } }),
    );
  });

  it('accepts an empty business list', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(ok(loginResponse))
      .mockResolvedValueOnce(ok({ businesses: [] }));
    const user = userEvent.setup();
    renderBusinessApp();

    await signInAndOpenBusinessTools(user);
    await user.click(screen.getByRole('button', { name: /list businesses/i }));

    expect(await screen.findByTestId('business-result')).toHaveTextContent(
      '{"businesses":[]}',
    );
  });

  it('creates a profile without sending owner_id', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(ok(loginResponse))
      .mockResolvedValueOnce(ok({ message: 'Business profile received', business: profile }, 201));
    const user = userEvent.setup();
    renderBusinessApp();

    await signInAndOpenBusinessTools(user);
    await user.click(screen.getByRole('button', { name: /create business/i }));

    expect(await screen.findByTestId('business-result')).toHaveTextContent(
      '"monthly_revenue":"25000.0000"',
    );
    const [url, options] = fetch.mock.calls[1];
    expect(url).toMatch(/\/businesses$/);
    expect(options?.method).toBe('POST');
    const requestBody = JSON.parse(String(options?.body));
    expect(requestBody).toEqual({
      business_name: 'Example Store',
      owner_name: 'Example Owner',
      business_type: 'Retail',
      monthly_revenue: '25000.0000',
    });
    expect(requestBody).not.toHaveProperty('owner_id');
  });

  it('retrieves a business by ID', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(ok(loginResponse))
      .mockResolvedValueOnce(ok({ business: profile }));
    const user = userEvent.setup();
    renderBusinessApp();

    await signInAndOpenBusinessTools(user);
    await user.click(screen.getByRole('button', { name: /get business/i }));

    expect(await screen.findByTestId('business-result')).toHaveTextContent(
      '"id":12',
    );
    expect(fetch.mock.calls[1][0]).toMatch(/\/businesses\/12$/);
    expect(fetch.mock.calls[1][1]?.headers).toEqual({
      Authorization: 'Bearer business-api-token',
    });
  });

  it('clears authentication when a protected business request returns 401', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(ok(loginResponse))
      .mockResolvedValueOnce(ok({ detail: 'Could not validate credentials' }, 401));
    const user = userEvent.setup();
    renderBusinessApp();

    await signInAndOpenBusinessTools(user);
    await user.click(screen.getByRole('button', { name: /list businesses/i }));

    expect(
      await screen.findByRole('heading', { name: /sign in to your account/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('auth-token')).toHaveTextContent('cleared');
  });
});
