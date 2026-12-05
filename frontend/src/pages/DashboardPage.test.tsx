import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../auth/AuthContext';
import { ProtectedRoute } from '../auth/ProtectedRoute';
import { LoginPage } from './LoginPage';
import { DashboardPage } from './DashboardPage';

const response = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const loginResult = {
  access_token: 'dashboard-test-token',
  token_type: 'bearer' as const,
  expires_in: 60,
};

const alphaBusiness = {
  id: 3,
  business_name: 'Alpha Shop',
  owner_name: 'Asha Owner',
  business_type: 'Retail',
  monthly_revenue: '1234.5000',
};

const betaBusiness = {
  id: 8,
  business_name: 'Beta Bakery',
  owner_name: 'Bala Owner',
  business_type: 'Food',
  monthly_revenue: '95000.0000',
};

function renderApp(initialPath = '/login') {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<p>Registration page</p>} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<DashboardPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

function mockLoginAndList(listResponse: Response) {
  return vi
    .spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(response(loginResult))
    .mockResolvedValueOnce(listResponse)
    .mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/category-summary')) return Promise.resolve(response({ category_summaries: [] }));
      if (url.includes('/monthly-summary')) return Promise.resolve(response({ monthly_summaries: [] }));
      if (url.includes('/summary')) return Promise.resolve(response({
        total_income: '0.0000', total_expenses: '0.0000', net_cash_flow: '0.0000', transaction_count: 0,
      }));
      return Promise.resolve(response({
        items: [], page: 1, page_size: 20, total_items: 0, total_pages: 0, has_next: false, has_previous: false,
      }));
    });
}

async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/login identifier/i), 'profile-owner');
  await user.type(screen.getByLabelText(/password/i), 'long-password');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
}

async function openWorkspace(user: ReturnType<typeof userEvent.setup>) {
  await signIn(user);
  expect(await screen.findByRole('heading', { name: /your business profile/i })).toBeInTheDocument();
}

async function fillProfileForm(user: ReturnType<typeof userEvent.setup>, revenue = '1200.0000') {
  await user.type(screen.getByLabelText(/business name/i), ' Corner Shop ');
  await user.type(screen.getByLabelText(/owner name/i), ' Sam Lee ');
  await user.type(screen.getByLabelText(/business type/i), ' Retail ');
  await user.type(screen.getByLabelText(/monthly revenue/i), revenue);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('business profile workspace', () => {
  it('shows a loading state while businesses are being fetched', async () => {
    let resolveList!: (value: Response) => void;
    const pendingList = new Promise<Response>((resolve) => {
      resolveList = resolve;
    });
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(response(loginResult))
      .mockImplementationOnce(() => pendingList);
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    expect(screen.getByRole('status')).toHaveTextContent(/loading your business profiles/i);

    await act(async () => {
      resolveList(response({ businesses: [] }));
    });
    expect(await screen.findByRole('heading', { name: /create your business profile/i })).toBeInTheDocument();
  });

  it('shows the creation form when the business list is empty', async () => {
    mockLoginAndList(response({ businesses: [] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);

    expect(await screen.findByRole('heading', { name: /create your business profile/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/business name/i)).toBeInTheDocument();
  });

  it('creates a profile with trimmed fields and displays the returned profile immediately', async () => {
    const created = {
      ...alphaBusiness,
      business_name: 'Corner Shop',
      owner_name: 'Sam Lee',
      monthly_revenue: '1200.0000',
    };
    const fetch = mockLoginAndList(response({ businesses: [] })).mockResolvedValueOnce(
      response({ message: 'Business profile received', business: created }, 201),
    );
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await fillProfileForm(user);
    await user.click(screen.getByRole('button', { name: /save business profile/i }));

    expect(await screen.findByRole('heading', { name: 'Corner Shop' })).toBeInTheDocument();
    expect(screen.getByText('Sam Lee')).toBeInTheDocument();
    expect(screen.getByText('Retail')).toBeInTheDocument();
    expect(screen.getByText(/1,200\.0000/)).toBeInTheDocument();
    const [url, options] = fetch.mock.calls[2];
    expect(url).toMatch(/\/businesses$/);
    expect(options?.method).toBe('POST');
    expect(JSON.parse(String(options?.body))).toEqual({
      business_name: 'Corner Shop',
      owner_name: 'Sam Lee',
      business_type: 'Retail',
      monthly_revenue: '1200.0000',
    });
  });

  it('shows required-field validation errors', async () => {
    mockLoginAndList(response({ businesses: [] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await user.click(screen.getByRole('button', { name: /save business profile/i }));

    expect(screen.getByText(/enter a business name/i)).toBeInTheDocument();
    expect(screen.getByText(/enter the owner name/i)).toBeInTheDocument();
    expect(screen.getByText(/enter a business type/i)).toBeInTheDocument();
    expect(screen.getByText(/enter monthly revenue/i)).toBeInTheDocument();
  });

  it('rejects whitespace-only text fields', async () => {
    mockLoginAndList(response({ businesses: [] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await user.type(screen.getByLabelText(/business name/i), '   ');
    await user.type(screen.getByLabelText(/owner name/i), '   ');
    await user.type(screen.getByLabelText(/business type/i), '   ');
    await user.type(screen.getByLabelText(/monthly revenue/i), '0');
    await user.click(screen.getByRole('button', { name: /save business profile/i }));

    expect(screen.getByText(/enter a business name/i)).toBeInTheDocument();
    expect(screen.getByText(/enter the owner name/i)).toBeInTheDocument();
    expect(screen.getByText(/enter a business type/i)).toBeInTheDocument();
  });

  it('rejects negative or malformed monthly revenue without numeric conversion', async () => {
    mockLoginAndList(response({ businesses: [] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await user.type(screen.getByLabelText(/business name/i), 'Shop');
    await user.type(screen.getByLabelText(/owner name/i), 'Owner');
    await user.type(screen.getByLabelText(/business type/i), 'Retail');
    await user.type(screen.getByLabelText(/monthly revenue/i), '-0.01');
    await user.click(screen.getByRole('button', { name: /save business profile/i }));

    expect(screen.getByText(/valid nonnegative amount/i)).toBeInTheDocument();
  });

  it('displays a single existing business automatically', async () => {
    mockLoginAndList(response({ businesses: [alphaBusiness] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);

    expect(await screen.findByRole('heading', { name: 'Alpha Shop' })).toBeInTheDocument();
    expect(screen.getByText('Asha Owner')).toBeInTheDocument();
    expect(screen.getByText('Retail')).toBeInTheDocument();
    expect(screen.getByText(/1,234\.5000/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/choose a business profile/i)).not.toBeInTheDocument();
  });

  it('allows selecting and switching between multiple business profiles', async () => {
    mockLoginAndList(response({ businesses: [alphaBusiness, betaBusiness] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    expect(await screen.findByRole('heading', { name: 'Alpha Shop' })).toBeInTheDocument();
    const selector = screen.getByLabelText(/choose a business profile/i);
    await user.selectOptions(selector, '8');

    expect(screen.getByRole('heading', { name: 'Beta Bakery' })).toBeInTheDocument();
    expect(screen.getByText('Bala Owner')).toBeInTheDocument();
    await user.selectOptions(selector, '3');
    expect(screen.getByRole('heading', { name: 'Alpha Shop' })).toBeInTheDocument();
  });

  it('shows a safe error and retry action when listing fails', async () => {
    mockLoginAndList(response({ detail: 'database password must not be shown' }, 500));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);

    expect(await screen.findByRole('alert')).toHaveTextContent(/could not load your profiles/i);
    expect(screen.queryByText(/database password/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument();
  });

  it('shows create API validation errors', async () => {
    const fetch = mockLoginAndList(response({ businesses: [] })).mockResolvedValueOnce(
      response({ detail: [{ loc: ['body', 'business_name'], msg: 'Invalid business name' }] }, 422),
    );
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await fillProfileForm(user);
    await user.click(screen.getByRole('button', { name: /save business profile/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid business name/i);
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it('prevents duplicate profile submissions while the create request is pending', async () => {
    let resolveCreate!: (value: Response) => void;
    const pendingCreate = new Promise<Response>((resolve) => {
      resolveCreate = resolve;
    });
    const fetch = mockLoginAndList(response({ businesses: [] })).mockImplementationOnce(
      () => pendingCreate,
    );
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: /create your business profile/i });
    await fillProfileForm(user);
    await user.click(screen.getByRole('button', { name: /save business profile/i }));
    expect(screen.getByRole('button', { name: /saving profile/i })).toBeDisabled();
    expect(fetch).toHaveBeenCalledTimes(3);

    await act(async () => {
      resolveCreate(response({ message: 'Business profile received', business: alphaBusiness }, 201));
    });
    expect(await screen.findByRole('heading', { name: 'Alpha Shop' })).toBeInTheDocument();
  });

  it('logs out through the existing authentication flow', async () => {
    mockLoginAndList(response({ businesses: [alphaBusiness] }));
    const user = userEvent.setup();
    renderApp();

    await openWorkspace(user);
    await screen.findByRole('heading', { name: 'Alpha Shop' });
    await user.click(screen.getByRole('button', { name: /log out/i }));

    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeInTheDocument();
  });

  it('redirects unauthenticated access to the protected workspace', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch');
    renderApp('/dashboard');

    expect(await screen.findByRole('heading', { name: /sign in to your account/i })).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });
});
