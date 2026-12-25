import { useState } from 'react';
import LegacyApp from './LegacyApp';
import ProjectWorkspace from './ProjectWorkspace';

function App() {
  const [view, setView] = useState<'workspace' | 'legacy'>('workspace');

  if (view === 'legacy') {
    return <LegacyApp onOpenWorkspace={() => setView('workspace')} />;
  }
  return <ProjectWorkspace onOpenLegacy={() => setView('legacy')} />;
}

export default App;
