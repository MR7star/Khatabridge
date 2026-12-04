import { useProtectedApi } from '../auth/AuthContext';

export type BusinessProfile = {
  id: number;
  business_name: string;
  owner_name: string;
  business_type: string;
  monthly_revenue: string;
};

export type BusinessProfileCreate = {
  business_name: string;
  owner_name: string;
  business_type: string;
  monthly_revenue: string;
};

export type BusinessListResponse = {
  businesses: BusinessProfile[];
};

export type BusinessCreateResponse = {
  message: string;
  business: BusinessProfile;
};

export type BusinessReadResponse = {
  business: BusinessProfile;
};

export function useBusinessApi() {
  const protectedRequest = useProtectedApi();

  return {
    listBusinesses: () =>
      protectedRequest<BusinessListResponse>('/businesses'),
    createBusiness: (profile: BusinessProfileCreate) =>
      protectedRequest<BusinessCreateResponse>('/businesses', {
        method: 'POST',
        body: profile,
      }),
    getBusiness: (businessId: number) =>
      protectedRequest<BusinessReadResponse>(`/businesses/${businessId}`),
  };
}
