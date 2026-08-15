import { Wrench } from 'lucide-react';
import './maintenance.css';

export default function MaintenancePage() {
  return (
    <main className="maintenance-page" aria-labelledby="maintenance-title">
      <section className="maintenance-notice">
        <div className="maintenance-mark" aria-hidden="true">
          <Wrench size={20} strokeWidth={1.7} />
        </div>
        <p className="maintenance-label">VonishAgent</p>
        <h1 id="maintenance-title">正在维护</h1>
        <p className="maintenance-copy">服务暂时不可用，请稍后再试。</p>
        <div className="maintenance-status" role="status">
          <span aria-hidden="true" />
          维护进行中
        </div>
      </section>
    </main>
  );
}
