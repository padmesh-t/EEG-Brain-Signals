// NeuroSense EEG — ESP32 + BioAmp EXG Pill
// Reads RAW EEG signals and sends batches to FastAPI server
// ALL filtering is done on the server side — this sketch sends raw ADC values
//
// Hardware:
//   - ESP32 Dev Board
//   - BioAmp EXG Pill (configured for EEG)
//
// Wiring:
//   BioAmp OUT  → ESP32 GPIO 34 (ADC input)
//   BioAmp VCC  → ESP32 3.3V
//   BioAmp GND  → ESP32 GND
//   BioAmp REF  → Reference electrode (earlobe)
//   BioAmp IN+  → Fp1 (forehead)
//   BioAmp IN-  → Fp2 (forehead)

#include <WiFi.h>
#include <HTTPClient.h>

// ── Configuration ───────────────────────────────────────────────
const char* WIFI_SSID     = "iQOO Neo9 Pro";
const char* WIFI_PASS     = "padmesh12";
const char* SERVER_URL    = "http://10.50.210.85:8000/data";
const char* DEVICE_ID      = "NS-A1B2C4";  // Unique per device — printed on product

#define INPUT_PIN       34      // BioAmp OUT → ESP32 GPIO 34
#define SAMPLE_RATE     256     // Hz — standard for EEG
#define BATCH_SIZE      256     // Samples per request (1 second)
#define LED_PIN         2       // Built-in LED for status

// ── Global State ────────────────────────────────────────────────
int sampleBuffer[BATCH_SIZE];
int sampleIndex = 0;
unsigned long lastSampleTime = 0;
unsigned long sampleIntervalUs = 1000000 / SAMPLE_RATE;

// ── WiFi Connection ─────────────────────────────────────────────
void connectWiFi() {
    Serial.print("Connecting to WiFi");
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
        digitalWrite(LED_PIN, !digitalRead(LED_PIN));
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.println("\nWiFi connected!");
        Serial.print("IP: ");
        Serial.println(WiFi.localIP());
        digitalWrite(LED_PIN, HIGH);
    } else {
        Serial.println("\nWiFi failed! Retrying in 10s...");
        digitalWrite(LED_PIN, LOW);
    }
}

// ── Send Batch to Server ────────────────────────────────────────
bool sendBatch() {
    if (WiFi.status() != WL_CONNECTED) {
        return false;
    }

    HTTPClient http;
    http.begin(SERVER_URL);
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(2000);  // 2 second timeout

    // Build JSON: {"device_id":"NS-XXXXXX","samples":[1802,1806,...],"timestamp":12345}
    String json = "{\"device_id\":\"";
    json += DEVICE_ID;
    json += "\",\"samples\":[";
    for (int i = 0; i < BATCH_SIZE; i++) {
        json += String(sampleBuffer[i]);
        if (i < BATCH_SIZE - 1) json += ",";
    }
    json += "],\"timestamp\":";
    json += String(millis());
    json += "}";

    int httpResponseCode = http.POST(json);
    http.end();

    return (httpResponseCode == 200);
}

// ── Setup ───────────────────────────────────────────────────────
void setup() {
    Serial.begin(115200);
    pinMode(LED_PIN, OUTPUT);
    pinMode(INPUT_PIN, INPUT);

    // Full 0-3.3V range
    analogSetAttenuation(ADC_11db);

    Serial.println("NeuroSense EEG starting...");
    Serial.print("Sample rate: ");
    Serial.print(SAMPLE_RATE);
    Serial.println(" Hz");
    Serial.print("Batch size: ");
    Serial.print(BATCH_SIZE);
    Serial.println(" samples");
    Serial.println("Sending RAW ADC values (no filtering on ESP32)");
    Serial.println();

    connectWiFi();
    lastSampleTime = micros();
}

// ── Main Loop ───────────────────────────────────────────────────
void loop() {
    // Reconnect WiFi if disconnected
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("WiFi disconnected, reconnecting...");
        digitalWrite(LED_PIN, LOW);
        connectWiFi();
        lastSampleTime = micros();
    }

    // Fixed-rate sampling
    unsigned long now = micros();
    if (now - lastSampleTime >= sampleIntervalUs) {
        lastSampleTime += sampleIntervalUs;

        // Read RAW ADC value (0-4095) — NO filtering
        int rawValue = analogRead(INPUT_PIN);

        sampleBuffer[sampleIndex] = rawValue;
        sampleIndex++;

        // Send batch when full
        if (sampleIndex >= BATCH_SIZE) {
            bool success = sendBatch();

            if (success) {
                // Quick blink on success
                digitalWrite(LED_PIN, LOW);
                delay(5);
                digitalWrite(LED_PIN, HIGH);
            } else {
                Serial.println("Failed to send batch");
            }

            sampleIndex = 0;
        }
    }
}
