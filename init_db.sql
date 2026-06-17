-- NeuroSense MySQL Database Schema
-- Run this in XAMPP phpMyAdmin or MySQL CLI

CREATE DATABASE IF NOT EXISTS neurosense;
USE neurosense;

-- Create dedicated application user (change password in production!)
CREATE USER IF NOT EXISTS 'neurosense'@'localhost' IDENTIFIED BY 'neurosense_password';
GRANT SELECT, INSERT, UPDATE, DELETE ON neurosense.* TO 'neurosense'@'localhost';
FLUSH PRIVILEGES;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
