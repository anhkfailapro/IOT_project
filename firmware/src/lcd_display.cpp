#include "lcd_display.h"

#include <LiquidCrystal_I2C.h>

#include "app_state.h"
#include "config.h"

static LiquidCrystal_I2C lcd(LCD_I2C_ADDR, LCD_COLS, LCD_ROWS);

void initLcd() {
  lcd.init();
  lcd.backlight();
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Microclimate IoT");
  lcd.setCursor(0, 1);
  lcd.print("Init sensors...");
}

void updateLcdDisplay() {
  char line0[17];
  char line1[17];

  snprintf(line0, sizeof(line0), "T:%4.1fC H:%4.1f%%", currentTempC, currentHumiPct);
  snprintf(line1, sizeof(line1), "F:%3d%% %s R:%.2f",
           currentFanSpeedPct,
           manualFanOverride ? "MAN" : "AUT",
           currentTinyMlRisk);

  lcd.setCursor(0, 0);
  lcd.print("                ");
  lcd.setCursor(0, 0);
  lcd.print(line0);

  lcd.setCursor(0, 1);
  lcd.print("                ");
  lcd.setCursor(0, 1);
  lcd.print(line1);
}
