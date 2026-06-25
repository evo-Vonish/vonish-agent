import { useEffect } from 'react';
import { AgentIDEShell } from '@/components/layout';
import { AuthGate } from '@/components/layout/AuthGate';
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
  return (
    <AuthGate>
      <AppContent />
    </AuthGate>
  );
}

export default App;
