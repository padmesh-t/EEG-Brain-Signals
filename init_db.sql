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
    user_id VARCHAR(50) UNIQUE NOT NULL,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guardians (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(100) NOT NULL,
    email VARCHAR(100) NOT NULL,
    phone VARCHAR(30) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guardian_requests (
    request_id INT AUTO_INCREMENT PRIMARY KEY,
    guardian_id INT NOT NULL,
    user_id VARCHAR(50) NOT NULL,
    status ENUM('pending', 'accepted', 'rejected') DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
    INDEX idx_guardian_requests_user (user_id),
    INDEX idx_guardian_requests_status (status)
);

CREATE TABLE IF NOT EXISTS guardian_user_mapping (
    mapping_id INT AUTO_INCREMENT PRIMARY KEY,
    guardian_id INT NOT NULL,
    user_id VARCHAR(50) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
    UNIQUE KEY uq_guardian_user (guardian_id, user_id),
    INDEX idx_mapping_user (user_id)
);

CREATE TABLE IF NOT EXISTS devices (
    id INT AUTO_INCREMENT PRIMARY KEY,
    device_id VARCHAR(50) UNIQUE NOT NULL,
    user_id VARCHAR(50) NOT NULL,
    device_name VARCHAR(100) DEFAULT 'My EEG Device',
    api_key VARCHAR(100) DEFAULT '',
    is_online BOOLEAN DEFAULT FALSE,
    last_seen TIMESTAMP NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    INDEX idx_devices_user (user_id)
);

-- Guardian Alert Notifications
CREATE TABLE IF NOT EXISTS guardian_alerts (
    alert_id INT AUTO_INCREMENT PRIMARY KEY,
    guardian_id INT NOT NULL,
    user_id VARCHAR(50) NOT NULL,
    device_id VARCHAR(50) NOT NULL,
    alert_type ENUM('immediate', 'sustained') NOT NULL,
    emotion VARCHAR(20) NOT NULL,
    confidence DECIMAL(5,1) DEFAULT 0.0,
    message VARCHAR(255) NOT NULL,
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
    INDEX idx_alerts_guardian (guardian_id),
    INDEX idx_alerts_guardian_unread (guardian_id, is_read),
    INDEX idx_alerts_guardian_created (guardian_id, created_at DESC),
    INDEX idx_alerts_user (user_id),
    INDEX idx_alerts_dedup (guardian_id, user_id, alert_type, created_at)
);

-- Web Push Subscriptions
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    guardian_id INT NOT NULL,
    endpoint VARCHAR(512) NOT NULL,
    p256dh VARCHAR(255) NOT NULL,
    auth_key VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
    UNIQUE KEY uq_push_endpoint (guardian_id, endpoint(255)),
    INDEX idx_push_guardian (guardian_id)
);
