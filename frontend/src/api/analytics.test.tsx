import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from '../auth/AuthContext';
import { useAnalyticsApi } from './analytics';

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { 'Content-Type': 'application/json' },
});

function ApiPanel() {
  const api = useAnalyticsApi();
  const auth = useAuth();
  return (
    <main>
      <button onClick={() => void api.getBusinessSummary(9, { start_date: '2026-01-01', end_date: '2026-01-31' })}>
        Summary
      </button>
      <button onClick={() => void api.getCategorySummary(9)}>Categories</button>
      <button onClick={() => void api.getMonthlySummary(9, { end_date: '2026-01-31' })}>Monthly</button>
      <output>{auth.token}</output>
    </main>
  );
}

function renderPanel() {
  function SignInButton() {
    const auth = useAuth();
    return <button onClick={() => auth.loginWith({ access_token: 'analytics-token', token_type: 'bearer', expires_in: 120 })}>Sign in fixture</button>;
  }
  return render(
    <AuthProvider>
      <MemoryRouter>
        <SignInButton />
        <ApiPanel />
      </MemoryRouter>
    </AuthProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('analytics API', () => {
  it('uses the protected API and sends the backend date parameters', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(response({})));
    const user = userEvent.setup();
    renderPanel();
    await user.click(screen.getByRole('button', { name: 'Sign in fixture' }));
    await user.click(screen.getByRole('button', { name: 'Summary' }));
    await user.click(screen.getByRole('button', { name: 'Categories' }));
    await user.click(screen.getByRole('button', { name: 'Monthly' }));

    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      expect.stringMatching(/\/businesses\/9\/summary\?start_date=2026-01-01&end_date=2026-01-31$/),
      expect.stringMatching(/\/businesses\/9\/category-summary$/),
      expect.stringMatching(/\/businesses\/9\/monthly-summary\?end_date=2026-01-31$/),
    ]);
    expect(fetch.mock.calls.every(([, options]) => new Headers(options?.headers).get('Authorization') === 'Bearer analytics-token')).toBe(true);
  });
});
