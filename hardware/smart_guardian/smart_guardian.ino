#include <DallasTemperature.h>
#include <OneWire.h>
#include <WebServer.h>
#include <WiFi.h>

// --- Final Pin Definitions (matched to breadboard wiring) ---
#define TEMP_PWR_PIN 14   // Powers DS18B20 Red (VCC) + 4.7k pull-up resistor
#define TEMP_DATA_PIN 13  // DS18B20 Yellow (DATA) wire
#define BUZZER_PIN 12     // Active buzzer (+) brown wire
#define RELAY_PIN 26      // 5V relay IN purple wire
#define SERVO_PIN 27      // SG90 servo signal wire
#define REED_1_PIN 32     // Reed switch #1 green wire (mapped to `door`)
#define REED_2_PIN 33     // Reed switch #2 blue wire (mapped to `plug`)

// --- Thresholds & Wi-Fi AP Config (matched to backend/app/config.py) ---
const float MAX_TEMP_C = 38.0;
const float MAX_CURRENT_MA = 800.0;
const char* AP_SSID = "EV_Charger_AP";
const char* AP_PASS = "12345678";

// --- Servo PWM Config (50 Hz, 16-bit resolution) ---
const int SERVO_FREQ = 50;
const int SERVO_RES = 16;
const int LOCK_ANGLE = 20;    // Safe locked angle (avoids 0-deg gear stall)
const int UNLOCK_ANGLE = 90;  // Unlocked angle

OneWire oneWire(TEMP_DATA_PIN);
DallasTemperature tempSensor(&oneWire);
WebServer server(80);

// --- System State ---
bool chargeEnabled = true;
bool eStopActive = false;
bool isCharging = false;
bool wasCharging = false;
bool reed1Closed = false;  // door interlock
bool reed2Closed = false;  // plug / gun dock interlock
bool overTemp = false;
bool overCurrent = false;
bool servoLocked = false;
int lastServoAngle = -1;

float currentTempC = 25.0;
float busVoltage = 0.0;
float current_mA = 0.0;
float power_mW = 0.0;
float energy_kWh = 0.0;
unsigned long lastEnergyMs = 0;
unsigned long lastTempMs = 0;
const unsigned long TEMP_INTERVAL_MS = 1000;

void moveServoClean(int angle) {
  if (angle == lastServoAngle) return;  // Already in position -> do not re-pulse
  lastServoAngle = angle;

  angle = constrain(angle, 20, 160);
  // Maps 0-180 deg to 1000-2000 us pulse width at 50 Hz (20,000 us period)
  uint32_t duty = map(angle, 0, 180, 3277, 6553);
  ledcWrite(SERVO_PIN, duty);
  delay(400);               // Allow horn to finish moving
  ledcWrite(SERVO_PIN, 0);  // Cut PWM drive -> zero vibration/hum at rest
}

void applySafetyOutputs() {
  if (isCharging) {
    digitalWrite(RELAY_PIN, LOW);
    moveServoClean(LOCK_ANGLE);
    servoLocked = true;
    if (!wasCharging) {
      digitalWrite(BUZZER_PIN, HIGH);
      delay(100);
      digitalWrite(BUZZER_PIN, LOW);
      wasCharging = true;
    } else {
      digitalWrite(BUZZER_PIN, LOW);
    }
  } else {
    digitalWrite(RELAY_PIN, HIGH);
    moveServoClean(UNLOCK_ANGLE);
    servoLocked = false;
    wasCharging = false;
  }
}

// Matches backend/app/schemas.py (`Telemetry`):
// Units: V, mA, mW, kWh, degC
String getStatusJSON() {
  String json = "{";
  json += "\"door\":" + String(reed1Closed ? "true" : "false") + ",";
  json += "\"plug\":" + String(reed2Closed ? "true" : "false") + ",";
  json += "\"volt\":" + String(busVoltage, 2) + ",";
  json += "\"curr\":" + String(current_mA, 1) + ",";
  json += "\"pwr\":" + String(power_mW, 1) + ",";
  json += "\"energy\":" + String(energy_kWh, 6) + ",";
  json += "\"temp\":" + String(currentTempC, 1) + ",";
  json += "\"overTemp\":" + String(overTemp ? "true" : "false") + ",";
  json += "\"overCurrent\":" + String(overCurrent ? "true" : "false") + ",";
  json += "\"eStop\":" + String(eStopActive ? "true" : "false") + ",";
  json += "\"charging\":" + String(isCharging ? "true" : "false") + ",";
  json += "\"servoLock\":" + String(servoLocked ? "true" : "false");
  json += "}";
  return json;
}

void handleStatus() { server.send(200, "application/json", getStatusJSON()); }

// Matches backend/app/hardware.py (`POST /api/estop`, toggle semantics)
void handleEStop() {
  eStopActive = !eStopActive;
  if (eStopActive) {
    isCharging = false;
    busVoltage = 0.0;
    current_mA = 0.0;
    power_mW = 0.0;
    applySafetyOutputs();
  }
  String resp = String("{\"eStop\":") + (eStopActive ? "true" : "false") + "}";
  server.send(200, "application/json", resp);
}

void handleRoot() {
  String html = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>EV Charger Interlock</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 20px; }
    .wrap { max-width: 480px; margin: auto; }
    h2 { margin-bottom: 16px; }
    .card { background: #1e293b; border-radius: 12px; padding: 16px; margin-bottom: 12px; }
    .row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #334155; }
    .row:last-child { border-bottom: none; }
    .ok { color: #4ade80; font-weight: 600; }
    .warn { color: #f87171; font-weight: 600; }
    button { width: 100%; padding: 14px; font-size: 16px; font-weight: 600; border: none; border-radius: 10px; cursor: pointer; background: #ef4444; color: white; }
  </style>
</head>
<body>
  <div class="wrap">
    <h2>EV Charging Interlock</h2>
    <div class="card">
      <div class="row"><span>Charging State</span><span id="state">--</span></div>
      <div class="row"><span>Door Interlock (D32)</span><span id="door">--</span></div>
      <div class="row"><span>Plug Interlock (D33)</span><span id="plug">--</span></div>
      <div class="row"><span>Temperature (D13)</span><span id="temp">--</span></div>
      <div class="row"><span>Bus Voltage (Est.)</span><span id="volt">--</span></div>
      <div class="row"><span>Charge Current (Est.)</span><span id="curr">--</span></div>
      <div class="row"><span>Live Power (Est.)</span><span id="pwr">--</span></div>
      <div class="row"><span>Session Energy (Est.)</span><span id="energy">--</span></div>
      <div class="row"><span>E-Stop</span><span id="estop">--</span></div>
    </div>
    <button onclick="toggleEStop()">Toggle Emergency Stop</button>
  </div>
  <script>
    async function toggleEStop() {
      await fetch('/api/estop', { method: 'POST' });
      refresh();
    }
    async function refresh() {
      const res = await fetch('/api/status');
      const d = await res.json();
      document.getElementById('state').innerHTML = d.charging ? '<span class="ok">CHARGING (LOCKED)</span>' : '<span class="warn">STOPPED (UNLOCKED)</span>';
      document.getElementById('door').innerHTML = d.door ? '<span class="ok">CLOSED</span>' : '<span class="warn">OPEN</span>';
      document.getElementById('plug').innerHTML = d.plug ? '<span class="ok">CONNECTED</span>' : '<span class="warn">REMOVED</span>';
      document.getElementById('temp').innerHTML = d.overTemp ? `<span class="warn">${d.temp} &deg;C (CUTOFF)</span>` : `${d.temp} &deg;C`;
      document.getElementById('volt').innerText = d.volt.toFixed(2) + ' V';
      document.getElementById('curr').innerText = d.curr.toFixed(1) + ' mA';
      document.getElementById('pwr').innerText = d.pwr.toFixed(1) + ' mW';
      document.getElementById('energy').innerText = d.energy.toFixed(6) + ' kWh';
      document.getElementById('estop').innerHTML = d.eStop ? '<span class="warn">ACTIVE</span>' : '<span class="ok">CLEAR</span>';
    }
    setInterval(refresh, 1000);
    refresh();
  </script>
</body>
</html>
)rawliteral";
  server.send(200, "text/html", html);
}

void setup() {
  Serial.begin(115200);

  // Power DS18B20 + 4.7k pull-up via D14
  pinMode(TEMP_PWR_PIN, OUTPUT);
  digitalWrite(TEMP_PWR_PIN, HIGH);
  delay(50);

  pinMode(RELAY_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(REED_1_PIN, INPUT_PULLUP);
  pinMode(REED_2_PIN, INPUT_PULLUP);

  // Safe default states on boot
  digitalWrite(RELAY_PIN, HIGH);
  digitalWrite(BUZZER_PIN, LOW);

  ledcAttach(SERVO_PIN, SERVO_FREQ, SERVO_RES);
  moveServoClean(UNLOCK_ANGLE);

  tempSensor.begin();
  // Non-blocking DS18B20 reads so HTTP polling stays responsive (<10 ms)
  tempSensor.setWaitForConversion(false);
  tempSensor.requestTemperatures();
  lastTempMs = millis();
  lastEnergyMs = millis();

  WiFi.softAP(AP_SSID, AP_PASS);
  server.on("/", handleRoot);
  server.on("/api/status", HTTP_GET, handleStatus);
  server.on("/status", HTTP_GET, handleStatus);  // legacy alias
  server.on("/api/estop", HTTP_POST, handleEStop);
  server.on("/toggle", HTTP_GET, []() {
    chargeEnabled = !chargeEnabled;
    server.send(200, "text/plain", "OK");
  });
  server.begin();

  Serial.print("Dashboard URL: http://");
  Serial.println(WiFi.softAPIP());
}

void loop() {
  server.handleClient();

  // 1. Read Reed Switches (LOW = magnet present / closed)
  // Swap REED_1_PIN / REED_2_PIN mapping here if door/plug magnets are reversed.
  reed1Closed = (digitalRead(REED_1_PIN) == LOW);
  reed2Closed = (digitalRead(REED_2_PIN) == LOW);

  // 2. Read Temperature Sensor (non-blocking, every 1s)
  unsigned long now = millis();
  if (now - lastTempMs >= TEMP_INTERVAL_MS) {
    float t = tempSensor.getTempCByIndex(0);
    if (t != DEVICE_DISCONNECTED_C) {
      currentTempC = t;
    }
    tempSensor.requestTemperatures();
    lastTempMs = now;
  }
  overTemp = (currentTempC >= MAX_TEMP_C);

  // 3. Evaluate Interlock & Estimated Power Metrics (replace with INA219 when wired)
  bool canCharge = (chargeEnabled && !eStopActive && reed1Closed && reed2Closed && !overTemp);
  busVoltage = canCharge ? 5.00 : 0.00;
  current_mA = canCharge ? 450.0 : 0.00;
  overCurrent = (current_mA >= MAX_CURRENT_MA);
  isCharging = (canCharge && !overCurrent);
  if (!isCharging) {
    busVoltage = 0.00;
    current_mA = 0.00;
  }
  power_mW = busVoltage * current_mA;

  float dtSec = (now - lastEnergyMs) / 1000.0;
  lastEnergyMs = now;
  if (isCharging && dtSec > 0.0) {
    // mW * s -> kWh (divide by 1000 mW/W * 1000 W/kW * 3600 s/h)
    energy_kWh += (power_mW * dtSec) / 3600000000.0;
  }

  // 4. Actuate Relay, Servo & Buzzer
  applySafetyOutputs();

  delay(5);
}
