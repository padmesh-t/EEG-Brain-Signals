import path from 'path';
import { fileURLToPath } from 'url';
import dotenv from 'dotenv';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
export const ROOT_DIR = path.resolve(__dirname, '..');

dotenv.config({ path: path.join(ROOT_DIR, '.env') });

export const PORT = parseInt(process.env.PORT || '8000', 10);
export const SAMPLING_RATE = 256;

export const DATA_DIR = path.join(ROOT_DIR, 'data');
export const MODEL_DIR = path.join(ROOT_DIR, 'models');
export const CSV_FILE = path.join(DATA_DIR, 'personal_eeg_data.csv');
export const CLIENT_DIST_DIR = path.join(ROOT_DIR, 'client', 'dist');

export const ALLOWED_ORIGINS = (process.env.CORS_ORIGINS || 'http://localhost:8000,http://localhost:5173')
  .split(',')
  .map((o) => o.trim())
  .filter(Boolean);

export const SESSION_TTL_HOURS = parseInt(process.env.SESSION_TTL_HOURS || '1', 10);
export const MAX_SESSIONS = 100;

// Signal Quality Thresholds
export const FLAT_SIGNAL_STD_THRESHOLD = 5;
export const CLIPPING_RATIO_THRESHOLD = 0.10;
export const CLIPPING_LOW = 10;
export const CLIPPING_HIGH = 4085;
export const NOISE_50HZ_THRESHOLD = 0.5;
export const HIGH_VARIANCE_THRESHOLD = 2000;
export const MIN_QUALITY_SCORE = 30;

// History & Sample Validation
export const MAX_HISTORY = 10;
export const MIN_SAMPLE_VALUE = 0;
export const MAX_SAMPLE_VALUE = 4095;
export const MAX_BATCH_SIZE = 1024;

// Assistant
export const OLLAMA_HOST = process.env.OLLAMA_HOST || 'http://localhost:11434';
export const GROQ_API_KEY = process.env.GROQ_API_KEY || '';

// MySQL
export const MYSQL_CONFIG = {
  host: process.env.MYSQL_HOST || 'localhost',
  port: parseInt(process.env.MYSQL_PORT || '3306', 10),
  user: process.env.MYSQL_USER || 'root',
  password: process.env.MYSQL_PASSWORD || '',
  database: process.env.MYSQL_DATABASE || 'neurosense',
  waitForConnections: true,
  connectionLimit: 5,
};

// Python executable
export const PYTHON_BIN = process.env.PYTHON_BIN || 'python';
