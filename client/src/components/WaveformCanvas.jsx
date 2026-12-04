import { useEffect, useRef, useState } from 'react';

export default function WaveformCanvas({
  waveData,
  variant = 'user',
  minVal,
  maxVal,
  stdVal,
  title = 'Live EEG waveform',
  subtitle = 'Inspect the EEG trace in real time. Touch or hover the waveform to expose amplitude and sample details.',
  badge = 'Live visualization',
  metaLabels = {
    min: 'Minimum value in the latest batch.',
    max: 'Maximum value in the latest batch.',
    std: 'Standard deviation of waveform variation.',
  },
}) {
  const canvasRef = useRef(null);
  const dataRef = useRef(waveData);
  dataRef.current = waveData;

  const [tooltip, setTooltip] = useState({
    visible: false,
    left: 18,
    top: 18,
    value: 'Amplitude 0',
    copy: 'Move over the trace to inspect the waveform.',
  });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let animId = 0;

    function resizeCanvas() {
      const ratio = window.devicePixelRatio || 1;
      canvas.width = canvas.offsetWidth * ratio;
      canvas.height = canvas.offsetHeight * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    }

    resizeCanvas();
    window.addEventListener('resize', resizeCanvas);

    function draw() {
      const w = canvas.offsetWidth;
      const h = canvas.offsetHeight;
      ctx.clearRect(0, 0, w, h);

      ctx.save();
      ctx.strokeStyle =
        variant === 'guardian' ? 'rgba(255, 184, 108, 0.05)' : 'rgba(255,255,255,.08)';
      ctx.lineWidth = 1;
      for (let i = 1; i < 6; i++) {
        ctx.beginPath();
        ctx.moveTo((w / 6) * i, 0);
        ctx.lineTo((w / 6) * i, h);
        ctx.stroke();
      }
      for (let i = 1; i < 4; i++) {
        ctx.beginPath();
        ctx.moveTo(0, (h / 4) * i);
        ctx.lineTo(w, (h / 4) * i);
        ctx.stroke();
      }
      ctx.restore();

      const visible = (dataRef.current || []).slice(-500);
      if (visible.length > 1) {
        ctx.save();
        const gradient = ctx.createLinearGradient(0, 0, w, 0);
        if (variant === 'guardian') {
          gradient.addColorStop(0, '#ffb86c');
          gradient.addColorStop(0.5, '#ff79c6');
          gradient.addColorStop(1, 'rgba(189, 147, 249, 0.2)');
          ctx.shadowColor = 'rgba(255, 184, 108, 0.25)';
          ctx.shadowBlur = 12;
        } else {
          gradient.addColorStop(0, 'rgba(86,216,255,.95)');
          gradient.addColorStop(0.35, 'rgba(74,182,255,.9)');
          gradient.addColorStop(0.7, 'rgba(125,139,255,.85)');
          gradient.addColorStop(1, 'rgba(125,139,255,.2)');
          ctx.shadowColor = 'rgba(86,216,255,.35)';
          ctx.shadowBlur = 18;
        }
        ctx.strokeStyle = gradient;
        ctx.lineWidth = 2.5;
        ctx.beginPath();

        visible.forEach((value, index) => {
          const px = (index / (visible.length - 1)) * w;
          const py = h - ((value / 4095) * h * 0.82 + h * 0.09);
          if (index === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });

        ctx.stroke();
        ctx.restore();
      }

      animId = requestAnimationFrame(draw);
    }

    animId = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener('resize', resizeCanvas);
    };
  }, [variant]);

  function handlePointerMove(e) {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = Math.min(Math.max(e.clientX - rect.left, 0), rect.width);
    const len = waveData.length || 1;
    const i = Math.round((len - 1) * (x / rect.width));
    const sample = waveData[i] || 0;
    const percent = ((sample / 4095) * 100).toFixed(1);

    setTooltip({
      visible: true,
      left: Math.min(rect.width - 240, Math.max(16, x + 12)),
      top: Math.min(rect.height - 90, Math.max(16, e.clientY - rect.top + 12)),
      value: `Amplitude ${sample}`,
      copy: `Sample ${i + 1} of ${len} · ${percent}% range`,
    });
  }

  return (
    <div className="card">
      <div className="section-title">
        <div>
          <h2>{title}</h2>
          <p>{subtitle}</p>
        </div>
        <div
          className="status-badge"
          style={
            variant === 'guardian'
              ? { background: 'rgba(72, 216, 164, 0.15)', color: 'var(--good)' }
              : undefined
          }
        >
          {badge}
        </div>
      </div>

      <div className="waveview">
        <canvas
          ref={canvasRef}
          onPointerMove={handlePointerMove}
          onPointerEnter={() => setTooltip((t) => ({ ...t, visible: true }))}
          onPointerLeave={() => setTooltip((t) => ({ ...t, visible: false }))}
        />
        <div
          className={`wave-tooltip ${tooltip.visible ? 'visible' : ''}`}
          style={{ left: `${tooltip.left}px`, top: `${tooltip.top}px` }}
        >
          <div className="tooltip-label">EEG sample</div>
          <div className="tooltip-value">{tooltip.value}</div>
          <div className="tooltip-copy">{tooltip.copy}</div>
        </div>
      </div>

      <div className="wave-meta">
        <div className="stat-pill">
          <strong>{minVal != null ? `Min ${minVal}` : 'Min --'}</strong>
          <span>{metaLabels.min}</span>
        </div>
        <div className="stat-pill">
          <strong>{maxVal != null ? `Max ${maxVal}` : 'Max --'}</strong>
          <span>{metaLabels.max}</span>
        </div>
        <div className="stat-pill">
          <strong>{stdVal != null ? `Std ${stdVal}` : 'Std --'}</strong>
          <span>{metaLabels.std}</span>
        </div>
      </div>
    </div>
  );
}
