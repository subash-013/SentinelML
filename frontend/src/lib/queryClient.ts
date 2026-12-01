import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { isUnauthorized } from "./api";

export const AUTH_QUERY_KEY = ["auth"] as const;

/** Any 401 (expired or missing session) sends the user back to the login screen. */
export function createQueryClient(): QueryClient {
  const signOutOnUnauthorized = (error: unknown) => {
    if (isUnauthorized(error)) queryClient.setQueryData(AUTH_QUERY_KEY, { username: null });
  };
  const queryClient: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError: signOutOnUnauthorized }),
    mutationCache: new MutationCache({ onError: signOutOnUnauthorized }),
    defaultOptions: {
      queries: { retry: (failureCount, error) => !isUnauthorized(error) && failureCount < 1, refetchOnWindowFocus: false },
    },
  });
  return queryClient;
}
