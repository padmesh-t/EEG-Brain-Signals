import mysql from 'mysql2/promise';
import { MYSQL_CONFIG } from './config.js';

let pool = null;

export async function initDb() {
  try {
    pool = mysql.createPool(MYSQL_CONFIG);
    const conn = await pool.getConnection();
    conn.release();
    console.log('[DB] MySQL connection pool created');
  } catch (err) {
    console.error('[DB] Failed to connect to MySQL:', err.message);
    console.warn('[DB] Auth and guardian linking will not work without MySQL');
    pool = null;
  }
}

export function getPool() {
  return pool;
}
