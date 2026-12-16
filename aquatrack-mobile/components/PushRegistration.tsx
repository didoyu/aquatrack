import { useEffect } from 'react';
import { useSessionStore } from '@/store/session';
import {
  AndroidPushSetupError,
  PushPermissionDeniedError,
  registerPushToken,
} from '@/utils/pushNotifications';

export function PushRegistration() {
  const user = useSessionStore((state) => state.user);

  useEffect(() => {
    if (user?.id != null && !user?.is_superuser) {
      void registerPushToken().catch((error: unknown) => {
        if (error instanceof PushPermissionDeniedError || error instanceof AndroidPushSetupError) return;
        console.error('AquaTrack push registration failed:', error);
      });
    }
  }, [user?.id, user?.is_superuser]);

  return null;
}
