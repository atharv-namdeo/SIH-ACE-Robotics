// Rover ESP32 -- IMU (MPU6050) + 4x MQ gas sensors, JSON over Serial.
//
// Wiring (per user spec):
//   MPU6050:  SDA -> GPIO21, SCL -> GPIO22 (ESP32 default I2C pins)
//   MQ-7  (CO)            AO -> GPIO34 (ADC1_CH6)
//   MQ-9  (CO/flammable)  AO -> GPIO35 (ADC1_CH7)
//   MQ-135 (air quality)  AO -> GPIO32 (ADC1_CH4)
//   MQ-4  (methane)       AO -> GPIO33 (ADC1_CH5)
//   L298N: ENA=14 IN1=27 IN2=26 IN3=25 IN4=13 ENB=12
//          (declared OUTPUT/LOW at boot for a safe idle state only --
//           this firmware never drives them; motor control is out of
//           scope for the telemetry task and VIN is disconnected anyway)
//
// MPU6050 has NO magnetometer and NO barometer -- only gyro + accel are
// physically available from this chip. Do not add fabricated mag/baro
// fields here; the dashboard is told explicitly that they're absent.
//
// JSON line format, one per read at ~20 Hz, on both Serial (USB) and
// Serial2 (GPIO16 RX2 / GPIO17 TX2, in case that UART is also wired to
// the Pi per the original wiring doc):
//   {"ts_ms":1234,"imu_ok":true,
//    "accel":{"x":0.01,"y":-0.02,"z":0.98},
//    "gyro":{"x":0.1,"y":-0.3,"z":0.0},
//    "gas":{"mq7":512,"mq9":480,"mq135":610,"mq4":455}}

#include <Wire.h>

const int PIN_SDA = 21;
const int PIN_SCL = 22;
const uint8_t MPU_ADDR = 0x68;

const int PIN_MQ7  = 34;
const int PIN_MQ9  = 35;
const int PIN_MQ135 = 32;
const int PIN_MQ4  = 33;

const int PIN_ENA = 14, PIN_IN1 = 27, PIN_IN2 = 26;
const int PIN_IN3 = 25, PIN_IN4 = 13, PIN_ENB = 12;

const unsigned long SAMPLE_INTERVAL_MS = 50; // ~20 Hz

bool mpuPresent = false;
unsigned long lastSample = 0;

bool mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

bool mpuWake() {
  return mpuWrite(0x6B, 0x00); // PWR_MGMT_1: clear sleep bit
}

// Burst-reads ACCEL_XOUT_H..GYRO_ZOUT_H (14 bytes: accel, temp, gyro).
bool mpuReadBurst(int16_t out[7]) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)MPU_ADDR, 14) != 14) return false;
  for (int i = 0; i < 7; i++) {
    int16_t hi = Wire.read();
    int16_t lo = Wire.read();
    out[i] = (hi << 8) | lo;
  }
  return true;
}

void setMotorsIdle() {
  pinMode(PIN_ENA, OUTPUT); pinMode(PIN_ENB, OUTPUT);
  pinMode(PIN_IN1, OUTPUT); pinMode(PIN_IN2, OUTPUT);
  pinMode(PIN_IN3, OUTPUT); pinMode(PIN_IN4, OUTPUT);
  digitalWrite(PIN_ENA, LOW); digitalWrite(PIN_ENB, LOW);
  digitalWrite(PIN_IN1, LOW); digitalWrite(PIN_IN2, LOW);
  digitalWrite(PIN_IN3, LOW); digitalWrite(PIN_IN4, LOW);
}

void i2cScan() {
  Serial.println("{\"event\":\"i2c_scan_start\"}");
  int found = 0;
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      char msg[48];
      snprintf(msg, sizeof(msg), "{\"event\":\"i2c_found\",\"addr\":\"0x%02X\"}", addr);
      Serial.println(msg);
      found++;
    }
  }
  char msg[48];
  snprintf(msg, sizeof(msg), "{\"event\":\"i2c_scan_done\",\"count\":%d}", found);
  Serial.println(msg);
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, 16, 17); // RX2=16, TX2=17

  setMotorsIdle();

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  delay(200); // let the MPU6050 finish its own power-on if VIN just landed

  i2cScan();

  mpuPresent = mpuWake();
  if (!mpuPresent) {
    // AD0 pin high wires the MPU6050 to 0x69 instead of the default 0x68
    Wire.beginTransmission(0x69);
    if (Wire.endTransmission() == 0) {
      Serial.println("{\"event\":\"mpu_at_0x69_not_0x68\"}");
    }
  }

  analogReadResolution(12); // 0-4095
}

void loop() {
  unsigned long now = millis();
  if (now - lastSample < SAMPLE_INTERVAL_MS) return;
  lastSample = now;

  int16_t raw[7] = {0};
  bool imuOk = mpuReadBurst(raw);
  if (!imuOk) {
    // Always retry the wake regardless of prior state -- the sensor may
    // have had no power at boot (e.g. VIN was intentionally disconnected)
    // and only come alive later. Gating this on a "was it present before"
    // flag would mean it can never self-recover without a manual reset.
    mpuPresent = mpuWake();
    imuOk = mpuPresent && mpuReadBurst(raw);
  } else {
    mpuPresent = true;
  }

  float ax = 0, ay = 0, az = 0, gx = 0, gy = 0, gz = 0;
  if (imuOk) {
    ax = raw[0] / 16384.0f; // +-2g range
    ay = raw[1] / 16384.0f;
    az = raw[2] / 16384.0f;
    gx = raw[4] / 131.0f;   // +-250 deg/s range
    gy = raw[5] / 131.0f;
    gz = raw[6] / 131.0f;
  }

  int mq7   = analogRead(PIN_MQ7);
  int mq9   = analogRead(PIN_MQ9);
  int mq135 = analogRead(PIN_MQ135);
  int mq4   = analogRead(PIN_MQ4);

  char line[256];
  snprintf(line, sizeof(line),
    "{\"ts_ms\":%lu,\"imu_ok\":%s,"
    "\"accel\":{\"x\":%.4f,\"y\":%.4f,\"z\":%.4f},"
    "\"gyro\":{\"x\":%.2f,\"y\":%.2f,\"z\":%.2f},"
    "\"gas\":{\"mq7\":%d,\"mq9\":%d,\"mq135\":%d,\"mq4\":%d}}",
    now, imuOk ? "true" : "false",
    ax, ay, az, gx, gy, gz,
    mq7, mq9, mq135, mq4);

  Serial.println(line);
  Serial2.println(line);
}
