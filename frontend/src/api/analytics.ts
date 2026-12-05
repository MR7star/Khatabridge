import { useProtectedApi } from '../auth/AuthContext';

export type DateRange = {
  start_date?: string;
  end_date?: string;
};

export type BusinessSummary = {
  total_income: string;
  total_expenses: string;
  net_cash_flow: string;
  transaction_count: number;
};

export type CategorySummaryItem = {
  category: string;
  total_income: string;
  total_expenses: string;
  net_cash_flow: string;
  transaction_count: number;
};

export type CategorySummary = {
  category_summaries: CategorySummaryItem[];
};

export type MonthlySummaryItem = {
  month: string;
  total_income: string;
  total_expenses: string;
  net_cash_flow: string;
  transaction_count: number;
};

export type MonthlySummary = {
  monthly_summaries: MonthlySummaryItem[];
};

function withDateRange(path: string, range: DateRange = {}) {
  const query = new URLSearchParams();
  if (range.start_date) query.set('start_date', range.start_date);
  if (range.end_date) query.set('end_date', range.end_date);
  const suffix = query.toString();
  return suffix ? `${path}?${suffix}` : path;
}

export function useAnalyticsApi() {
  const protectedRequest = useProtectedApi();
  return {
    getBusinessSummary: (businessId: number, range?: DateRange) =>
      protectedRequest<BusinessSummary>(withDateRange(`/businesses/${businessId}/summary`, range)),
    getCategorySummary: (businessId: number) =>
      protectedRequest<CategorySummary>(`/businesses/${businessId}/category-summary`),
    getMonthlySummary: (businessId: number, range?: DateRange) =>
      protectedRequest<MonthlySummary>(withDateRange(`/businesses/${businessId}/monthly-summary`, range)),
  };
}
