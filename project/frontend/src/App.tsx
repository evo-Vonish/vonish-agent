import { useEffect } from 'react';
import { AgentIDEShell } from '@/components/layout/AgentIDEShell';
import { AuthGate } from '@/components/layout/AuthGate';
import { PresentStandalone } from '@/components/design/PresentStandalone';
import { useChatStore } from '@/stores/chatStore';
import { useAuthStore } from '@/stores/authStore';

function AppContent() {
  const initialize = useChatStore((state) => state.initialize);
  const authStatus = useAuthStore((state) => state.status);

  useEffect(() => {
    if (authStatus !== 'authenticated') return;
    void initialize();
  }, [authStatus, initialize]);

  return <AgentIDEShell />;
}

function App() {
  // New-window presentation host: a pure client-local render that boots straight
  // into PresentStandalone, skipping AuthGate entirely (zero backend calls).
  if (new URLSearchParams(window.location.search).has('designPresent')) {
    return <PresentStandalone />;
  }

  return (
    <AuthGate>
      <AppContent />
    </AuthGate>
  );
}

export default App;
