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

const unsigned long SAMPLE_INTERVAL_MS = 50;

bool mpuPresent = false;
unsigned long lastSample = 0;

bool mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

bool mpuWake() {
  return mpuWrite(0x6B, 0x00);
}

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
  Serial2.begin(115200, SERIAL_8N1, 16, 17);

  setMotorsIdle();

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  delay(200);

  i2cScan();

  mpuPresent = mpuWake();
  if (!mpuPresent) {
    Wire.beginTransmission(0x69);
    if (Wire.endTransmission() == 0) {
      Serial.println("{\"event\":\"mpu_at_0x69_not_0x68\"}");
    }
  }

  analogReadResolution(12);
}

void loop() {
  unsigned long now = millis();
  if (now - lastSample < SAMPLE_INTERVAL_MS) return;
  lastSample = now;

  int16_t raw[7] = {0};
  bool imuOk = mpuReadBurst(raw);
  if (!imuOk) {
    mpuPresent = mpuWake();
    imuOk = mpuPresent && mpuReadBurst(raw);
  } else {
    mpuPresent = true;
  }

  float ax = 0, ay = 0, az = 0, gx = 0, gy = 0, gz = 0;
  if (imuOk) {
    ax = raw[0] / 16384.0f;
    ay = raw[1] / 16384.0f;
    az = raw[2] / 16384.0f;
    gx = raw[4] / 131.0f;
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
