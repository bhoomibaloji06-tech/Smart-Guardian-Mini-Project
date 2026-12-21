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
#define REED_1_PIN 32     // Reed switch #1 green wire
#define REED_2_PIN 33     // Reed switch #2 blue wire

// --- Thresholds & Wi-Fi AP Config ---
const float MAX_TEMP_C = 45.0;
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
bool isCharging = false;
bool wasCharging = false;
bool reed1Closed = false;
bool reed2Closed = false;
bool overTemp = false;
int lastServoAngle = -1;

float currentTempC = 25.0;
float busVoltage = 0.0;
float current_mA = 0.0;
float power_W = 0.0;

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

String getStatusJSON() {
  String json = "{";
  json += "\"charging\":" + String(isCharging ? "true" : "false") + ",";
  json += "\"enabled\":" + String(chargeEnabled ? "true" : "false") + ",";
  json += "\"reed1\":" + String(reed1Closed ? "true" : "false") + ",";
  json += "\"reed2\":" + String(reed2Closed ? "true" : "false") + ",";
  json += "\"overTemp\":" + String(overTemp ? "true" : "false") + ",";
  json += "\"temp\":" + String(currentTempC, 1) + ",";
  json += "\"voltage\":" + String(busVoltage, 2) + ",";
  json += "\"current\":" + String(current_mA, 1) + ",";
  json += "\"power\":" + String(power_W, 2);
  json += "}";
  return json;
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
    button { width: 100%; padding: 14px; font-size: 16px; font-weight: 600; border: none; border-radius: 10px; cursor: pointer; background: #3b82f6; color: white; }
  </style>
</head>
<body>
  <div class="wrap">
    <h2>EV Charging Interlock</h2>
    <div class="card">
      <div class="row"><span>Charging State</span><span id="state">--</span></div>
      <div class="row"><span>Reed Switch 1 (D32)</span><span id="r1">--</span></div>
      <div class="row"><span>Reed Switch 2 (D33)</span><span id="r2">--</span></div>
      <div class="row"><span>Temperature (D13)</span><span id="temp">--</span></div>
      <div class="row"><span>Bus Voltage (Est.)</span><span id="volt">--</span></div>
      <div class="row"><span>Charge Current (Est.)</span><span id="curr">--</span></div>
      <div class="row"><span>Live Power (Est.)</span><span id="pwr">--</span></div>
    </div>
    <button onclick="toggleCharge()">Toggle Charging Enable</button>
  </div>
  <script>
    async function toggleCharge() {
      await fetch('/toggle');
      refresh();
    }
    async function refresh() {
      const res = await fetch('/status');
      const d = await res.json();
      document.getElementById('state').innerHTML = d.charging ? '<span class="ok">CHARGING (LOCKED)</span>' : '<span class="warn">STOPPED (UNLOCKED)</span>';
      document.getElementById('r1').innerHTML    = d.reed1 ? '<span class="ok">CLOSED</span>' : '<span class="warn">OPEN</span>';
      document.getElementById('r2').innerHTML    = d.reed2 ? '<span class="ok">CLOSED</span>' : '<span class="warn">OPEN</span>';
      document.getElementById('temp').innerHTML  = d.overTemp ? `<span class="warn">${d.temp} &deg;C (CUTOFF)</span>` : `${d.temp} &deg;C`;
      document.getElementById('volt').innerText  = d.voltage.toFixed(2) + ' V';
      document.getElementById('curr').innerText  = d.current.toFixed(1) + ' mA';
      document.getElementById('pwr').innerText   = d.power.toFixed(2) + ' W';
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

  WiFi.softAP(AP_SSID, AP_PASS);
  server.on("/", handleRoot);
  server.on("/status", []() { server.send(200, "application/json", getStatusJSON()); });
  server.on("/toggle", []() {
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
  reed1Closed = (digitalRead(REED_1_PIN) == LOW);
  reed2Closed = (digitalRead(REED_2_PIN) == LOW);

  // 2. Read Temperature Sensor
  tempSensor.requestTemperatures();
  float t = tempSensor.getTempCByIndex(0);
  if (t != DEVICE_DISCONNECTED_C) {
    currentTempC = t;
  }
  overTemp = (currentTempC >= MAX_TEMP_C);

  // 3. Evaluate Interlock & Estimated Power Metrics
  isCharging = (chargeEnabled && reed1Closed && reed2Closed && !overTemp);
  busVoltage = isCharging ? 5.00 : 0.00;
  current_mA = isCharging ? 450.0 : 0.00;
  power_W = (busVoltage * current_mA) / 1000.0;

  // 4. Actuate Relay, Servo & Buzzer
  if (isCharging) {
    digitalWrite(RELAY_PIN, LOW);
    moveServoClean(LOCK_ANGLE);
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
    wasCharging = false;
  }

  delay(50);
}
