import { useProtectedApi } from '../auth/AuthContext';

export type TransactionType = 'income' | 'expense';

export type Transaction = {
  id: number;
  business_id: number;
  transaction_date: string;
  description: string;
  amount: string;
  transaction_type: TransactionType;
  category: string | null;
  created_at: string;
};

export type TransactionCreate = {
  transaction_date: string;
  description: string;
  amount: string;
  transaction_type: TransactionType;
  category?: string | null;
};

export type PaginatedTransactions = {
  items: Transaction[];
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
};

export type TransactionCreateResponse = { transaction: Transaction };

export function useTransactionApi() {
  const protectedRequest = useProtectedApi();
  return {
    listTransactions: (
      businessId: number,
      options: { page: number; page_size: number; category?: string },
    ) => {
      const query = new URLSearchParams({
        page: String(options.page),
        page_size: String(options.page_size),
      });
      if (options.category !== undefined) query.set('category', options.category);
      return protectedRequest<PaginatedTransactions>(
        `/businesses/${businessId}/transactions?${query.toString()}`,
      );
    },
    createTransaction: (businessId: number, transaction: TransactionCreate) =>
      protectedRequest<TransactionCreateResponse>(
        `/businesses/${businessId}/transactions`,
        { method: 'POST', body: transaction },
      ),
  };
}
