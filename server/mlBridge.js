import { spawn } from 'child_process';
import path from 'path';
import readline from 'readline';
import { fileURLToPath } from 'url';
import { PYTHON_BIN } from './config.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WORKER_SCRIPT = path.join(__dirname, 'ml_worker.py');

class MLBridge {
  constructor() {
    this.proc = null;
    this.nextId = 1;
    this.pending = new Map();
    this.modelLoaded = false;
  }

  start() {
    if (this.proc) return;

    this.proc = spawn(PYTHON_BIN, ['-u', WORKER_SCRIPT], {
      stdio: ['pipe', 'pipe', 'pipe'],
    });

    const rl = readline.createInterface({ input: this.proc.stdout });
    rl.on('line', (line) => {
      if (!line.trim()) return;
      try {
        const msg = JSON.parse(line);
        const entry = this.pending.get(msg.id);
        if (!entry) return;
        this.pending.delete(msg.id);
        clearTimeout(entry.timer);
        if (msg.ok) {
          entry.resolve(msg.result);
        } else {
          entry.reject(new Error(msg.error || 'Python ML worker error'));
        }
      } catch (err) {
        console.error('[MLBridge] Invalid JSON from worker:', line, err.message);
      }
    });

    this.proc.stderr.on('data', (chunk) => {
      const text = chunk.toString().trim();
      if (text) console.error('[MLWorker stderr]', text);
    });

    this.proc.on('exit', (code, signal) => {
      console.warn(`[MLBridge] Python worker exited (code=${code}, signal=${signal})`);
      for (const [, entry] of this.pending.entries()) {
        clearTimeout(entry.timer);
        entry.reject(new Error('Python ML worker exited'));
      }
      this.pending.clear();
      this.proc = null;
    });

    this.checkHealth().catch((err) => {
      console.warn('[MLBridge] Initial health check failed:', err.message);
    });
  }

  call(cmd, payload = {}, timeoutMs = 15000) {
    if (!this.proc) {
      this.start();
    }
    return new Promise((resolve, reject) => {
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`MLBridge timeout on command '${cmd}'`));
      }, timeoutMs);

      this.pending.set(id, { resolve, reject, timer });
      try {
        this.proc.stdin.write(JSON.stringify({ id, cmd, ...payload }) + '\n');
      } catch (err) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(err);
      }
    });
  }

  async checkHealth() {
    const res = await this.call('health', {}, 15000);
    this.modelLoaded = Boolean(res.model_loaded);
    return this.modelLoaded;
  }

  async predict(features) {
    const res = await this.call('predict', { features }, 10000);
    this.modelLoaded = Boolean(res.model_loaded);
    return res;
  }

  async train() {
    const res = await this.call('train', {}, 180000);
    if (res && res.success) {
      this.modelLoaded = true;
    }
    return res;
  }

  async tts(text) {
    return this.call('tts', { text }, 30000);
  }

  stop() {
    if (this.proc) {
      this.proc.kill();
      this.proc = null;
    }
  }
}

export const mlBridge = new MLBridge();
