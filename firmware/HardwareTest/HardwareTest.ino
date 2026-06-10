// NeuroSense EEG — Hardware Test Sketch
// Use this to verify BioAmp EXG Pill is working before running the main sketch
//
// Opens Serial Plotter at 115200 baud to visualize raw EEG signal
// No WiFi needed — just USB connection to PC
//
// Wiring:
//   BioAmp OUT  → ESP32 GPIO 34
//   BioAmp VCC  → ESP32 3.3V
//   BioAmp GND  → ESP32 GND
//   BioAmp REF  → Reference electrode (earlobe)
//   BioAmp IN+  → Fp1 (forehead)
//   BioAmp IN-  → Fp2 (forehead)

#define INPUT_PIN 34
#define BAUD_RATE 115200

// Simple bandpass filter (0.5 - 30 Hz) for EEG visualization
float eegFilter(float input) {
    static float z1 = 0, z2 = 0, z3 = 0, z4 = 0;

    // High-pass filter (removes DC offset and drift)
    float hp = input - 2.0f * z1 - z2;
    hp = 0.005f * hp + 0.01f * z1 + 0.005f * z2;
    z2 = z1;
    z1 = hp;

    // Low-pass filter (removes noise above 30 Hz)
    float lp = hp;
    lp = 0.02f * lp + 0.04f * z3 + 0.02f * z4;
    z4 = z3;
    z3 = lp;

    return lp;
}

void setup() {
    Serial.begin(BAUD_RATE);
    analogSetAttenuation(ADC_11db);

    Serial.println("NeuroSense EEG - Hardware Test");
    Serial.println("Open Serial Plotter (115200 baud) to see EEG signal");
    Serial.println("Place electrodes and wait 5 seconds for signal to stabilize...");
    Serial.println();
}

void loop() {
    int raw = analogRead(INPUT_PIN);
    float filtered = eegFilter((float)raw);

    // Print raw and filtered values for Serial Plotter
    Serial.print(raw);
    Serial.print(",");
    Serial.println(filtered);

    delay(10);  // ~100 Hz sampling for visualization
}
