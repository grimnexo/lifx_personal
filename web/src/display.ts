import { useAuth } from './auth';

export function useDisplay() {
  const { user, saveAccount } = useAuth();
  return {
    showIps: user?.showIps ?? false,
    hour24: user?.hour24 ?? true,
    update: (patch: { showIps?: boolean; hour24?: boolean }) => { void saveAccount(patch); },
  };
}
