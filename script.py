from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
import re
import sys
import time
import os
import tempfile
import traceback
from nanonets import NANONETSOCR
import threading

from dotenv import load_dotenv
load_dotenv()

def _get_bool(name, default=False):
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1","true","yes","y")

def _get_int(name, default):
    try:
        return int(os.getenv(name, default))
    except Exception:
        return default

def _get_float(name, default):
    try:
        return float(os.getenv(name, default))
    except Exception:
        return default

def _get_list(name, default_list):
    v = os.getenv(name)
    if not v:
        return default_list
    return [s.strip() for s in v.split(",") if s.strip()]

DRIVER_PATH = os.getenv("DRIVER_PATH", r"C:\Users\Usuario\OneDrive\chromedriver-win64\chromedriver.exe")
USERNAME = os.getenv("USER_LOGIN", "202300611")
PASSWORD = os.getenv("USER_PASSWORD", "8032728J46")
BIRTH_DAY = os.getenv("BIRTH_DAY", "03")
BIRTH_MONTH = os.getenv("BIRTH_MONTH", "03")
BIRTH_YEAR = os.getenv("BIRTH_YEAR", "2005")
CODIGOS_ACCESO = _get_list("CODIGOS_ACCESO", ["N72WK", "R6TZP", "X99RT", "8HXLM", "LF3DA"])
SUBJECT_NAME = os.getenv("SUBJECT_NAME", "REDES DE COMPUTADORAS")
TIMEOUT = _get_int("TIMEOUT", 10)
GROUP_NUMBER = os.getenv("GROUP_NUMBER", "1")
GROUP_TEACHER = os.getenv("GROUP_TEACHER", "MONTOYA BURGOS YONY RICHARD")
KEEP_BROWSER_OPEN = _get_bool("KEEP_BROWSER_OPEN", True)
MAX_REFRESH_ATTEMPTS = _get_int("MAX_REFRESH_ATTEMPTS", 6)
REFRESH_WAIT = _get_float("REFRESH_WAIT", 1.2)
RESTART_MODE = os.getenv("RESTART_MODE", "hard")
MAX_RESTARTS = _get_int("MAX_RESTARTS", 5)
RESTART_BACKOFF = _get_int("RESTART_BACKOFF", 2)
PAGE_LOAD_RETRIES = _get_int("PAGE_LOAD_RETRIES", 3)
PAGE_LOAD_BACKOFF = _get_int("PAGE_LOAD_BACKOFF", 2)

INACTIVITY_THRESHOLD = _get_int("INACTIVITY_THRESHOLD", 30)
RELOAD_ATTEMPTS_ON_INACTIVITY = _get_int("RELOAD_ATTEMPTS_ON_INACTIVITY", 2)
WAIT_AFTER_REFRESH = _get_int("WAIT_AFTER_REFRESH", 6)
WATCHDOG_POLL = _get_int("WATCHDOG_POLL", 3)

CAPTCHA_MAX_ATTEMPTS = _get_int("CAPTCHA_MAX_ATTEMPTS", 5)
CAPTCHA_RETRY_WAIT = _get_float("CAPTCHA_RETRY_WAIT", 1.2)

NANONETS_TOKEN = os.getenv("NANONETS_TOKEN", "")

class PageLoadError(Exception):
    pass

def normalize_text(s):
    if s is None:
        return ""
    s = s.replace("\u00A0", " ")
    s = re.sub(r"\s+", " ", s).strip().upper()
    return s

def init_ocr():
    m = NANONETSOCR()
    m.set_token('b59a493f-7956-11f0-b87d-060593493ad9')
    return m

def _clean_ocr_text(txt):
    if not txt:
        return None
    txt = re.sub(r'\s+', '', txt.strip())
    txt = re.sub(r'[^a-zA-Z0-9]', '', txt)
    return txt.upper() if txt else None

def ocr_via_nanonets(model, local_image_path):
    try:
        txt = None
        try:
            txt = model.convert_to_string(local_image_path)
        except Exception:
            pass
        if not txt or not txt.strip():
            try:
                pred = model.convert_to_prediction(local_image_path)
                if pred and 'prediction' in pred and len(pred['prediction']) > 0:
                    txt = pred['prediction'][0].get('ocr_text', '')
            except Exception:
                pass
        return _clean_ocr_text(txt)
    except Exception:
        return None

def ocr_via_nanonets_bytes(model, png_bytes):
    try:
        if hasattr(model, 'convert_bytes'):
            try:
                txt = model.convert_bytes(png_bytes)
                return _clean_ocr_text(txt)
            except Exception:
                pass
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        try:
            tmp.write(png_bytes)
            tmp.flush()
            tmp.close()
            return ocr_via_nanonets(model, tmp.name)
        finally:
            try:
                os.unlink(tmp.name)
            except Exception:
                pass
    except Exception:
        return None

def create_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    options.page_load_strategy = 'eager'
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    wait = WebDriverWait(driver, TIMEOUT)
    return driver, wait

def finish_and_wait(driver, exit_code=0, message=None):
    try:
        if message:
            print(message)
        if KEEP_BROWSER_OPEN:
            print("\n>>> Mantendré el navegador abierto. Presiona Enter para cerrar...")
            try:
                input()
            except Exception:
                pass
        try:
            driver.quit()
        except Exception:
            pass
    finally:
        raise SystemExit(exit_code)

def trigger_restart_due_to_page_failure(driver, reason):
    print(f"[FATAL] {reason}")
    try:
        driver.quit()
    except Exception:
        pass
    raise PageLoadError(reason)

def submit_subject_js(driver, subject_upper, timeout=5):
    js = """
    const subj = arguments[0];
    const rows = document.querySelectorAll('table tr');
    for(let r of rows){
      const txt = (r.innerText||'').toUpperCase();
      if(txt.indexOf(subj)!==-1){
        const candidates = Array.from(r.querySelectorAll('button,input[type=button],a'));
        for(let c of candidates){
          const t = (c.innerText||c.value||'').toString().toUpperCase();
          if(t.indexOf('INSCRIB')!==-1 || t.indexOf('ANADIR')!==-1 || t.indexOf('AÑAD')!==-1) { try{ c.click(); return 'clicked'; }catch(e){} }
        }
        const f = r.querySelector('form');
        if(f){ try{ f.submit(); return 'submitted'; }catch(e){} }
        return 'found-no-button';
      }
    }
    return null;
    """
    end = time.time() + timeout
    while time.time() < end:
        try:
            res = driver.execute_script(js, subject_upper)
            if res:
                return res
        except WebDriverException:
            pass
        time.sleep(0.08)
    return None

def find_group_option_value_js(driver, GROUP_LABEL_NORMAL, GROUP_NUMBER, timeout=4, poll_interval=0.12):
    end = time.time() + timeout
    js_search = """
    const label = arguments[0];
    const num = arguments[1];
    const sel = document.getElementsByName('grupo')[0];
    if(!sel) return null;
    for(let i=0;i<sel.options.length;i++){
        try{
            const txt = (sel.options[i].text || '').toString().toUpperCase();
            if(txt.indexOf(label) !== -1 || txt.indexOf(num) !== -1) return sel.options[i].value;
        }catch(e){}
    }
    return null;
    """
    while time.time() < end:
        try:
            val = driver.execute_script(js_search, GROUP_LABEL_NORMAL, GROUP_NUMBER)
            if val:
                return val
        except WebDriverException:
            pass
        time.sleep(poll_interval)
    return None

def click_estado_inscripcion_if_available(driver):
    try:
        f = driver.find_element(By.XPATH, "//form[contains(@action,'stud_inscripcion.asp') and contains(@action,'idCat=39')]")
        b = f.find_element(By.TAG_NAME, "button")
        driver.execute_script("arguments[0].click();", b)
        try:
            WebDriverWait(driver, 5).until(EC.url_changes(driver.current_url))
        except Exception:
            pass
        return True
    except NoSuchElementException:
        try:
            b2 = driver.find_element(By.XPATH, "//button[contains(normalize-space(.), 'Ir a Estado de Inscripción')]")
            driver.execute_script("arguments[0].click();", b2)
            try:
                WebDriverWait(driver, 5).until(EC.url_changes(driver.current_url))
            except Exception:
                pass
            return True
        except NoSuchElementException:
            return False
    except Exception:
        return False

def touch_progress():
    global LAST_PROGRESS
    LAST_PROGRESS = time.time()

def start_watchdog(driver, stop_event):
    global LAST_PROGRESS
    print(f"[WATCHDOG] Iniciado (umbral {INACTIVITY_THRESHOLD}s).")
    try:
        while not stop_event.wait(WATCHDOG_POLL):
            elapsed = time.time() - LAST_PROGRESS
            if elapsed < INACTIVITY_THRESHOLD:
                continue
            print(f"[WATCHDOG] {elapsed:.1f}s sin progreso. Intento de recarga de pestaña...")
            reloaded_ok = False
            for attempt in range(1, RELOAD_ATTEMPTS_ON_INACTIVITY + 1):
                try:
                    print(f"[WATCHDOG] Recarga de pestaña #{attempt}...")
                    try:
                        a = driver.find_element(By.CSS_SELECTOR, "a[onclick*='location.reload'], a[onclick*='location.reload()']")
                        driver.execute_script("arguments[0].click();", a)
                    except Exception:
                        try:
                            driver.execute_script("location.reload();")
                        except Exception:
                            driver.refresh()
                    t0 = time.time()
                    while time.time() - t0 < WAIT_AFTER_REFRESH:
                        if time.time() - LAST_PROGRESS < INACTIVITY_THRESHOLD:
                            reloaded_ok = True
                            break
                        time.sleep(0.4)
                    if reloaded_ok:
                        print("[WATCHDOG] Progreso detectado tras recarga de pestaña.")
                        break
                    else:
                        print("[WATCHDOG] No hubo progreso tras esta recarga.")
                except Exception as e:
                    print(f"[WATCHDOG][WARN] {e}")
                    time.sleep(0.3)
            if not reloaded_ok:
                print("[WATCHDOG] No hubo progreso tras múltiples recargas de pestaña. Reiniciando.")
                try:
                    trigger_restart_due_to_page_failure(driver, "No hubo progreso tras recargas de pestaña por watchdog")
                except Exception:
                    if RESTART_MODE == "hard":
                        try:
                            driver.quit()
                        except Exception:
                            pass
                        os.execv(sys.executable, [sys.executable] + sys.argv)
                    else:
                        raise
    except Exception as e:
        print(f"[WATCHDOG][FATAL] {e}")
    finally:
        print("[WATCHDOG] Finalizado.")

def main_flow(driver, wait, model):
    for attempt in range(1, PAGE_LOAD_RETRIES + 1):
        try:
            driver.get("https://websis.umss.edu.bo/serv_estudiantes.asp")
            username_input = WebDriverWait(driver, 8).until(EC.presence_of_element_located((By.ID, "idCuenta")))
            break
        except (TimeoutException, WebDriverException) as e:
            if attempt >= PAGE_LOAD_RETRIES:
                trigger_restart_due_to_page_failure(driver, f"driver.get falló: {e}")
            else:
                time.sleep(PAGE_LOAD_BACKOFF * attempt)
    touch_progress()

    captcha_solved = False
    captcha_attempts = 0
    login_start_url = driver.current_url

    while captcha_attempts < CAPTCHA_MAX_ATTEMPTS and not captcha_solved:
        captcha_attempts += 1
        try:
            username_input = wait.until(EC.presence_of_element_located((By.ID, "idCuenta")))
            password_input = wait.until(EC.presence_of_element_located((By.ID, "idContrasena")))
            Select(wait.until(EC.presence_of_element_located((By.ID, "idDia")))).select_by_value(BIRTH_DAY)
            Select(wait.until(EC.presence_of_element_located((By.ID, "idMes")))).select_by_value(BIRTH_MONTH)
            Select(wait.until(EC.presence_of_element_located((By.ID, "idAnio")))).select_by_value(BIRTH_YEAR)
            captcha_input = wait.until(EC.presence_of_element_located((By.ID, "idCodigo")))
        except (TimeoutException, NoSuchElementException, WebDriverException) as e:
            print(f"[WARN] No pude ubicar inputs de login en este ciclo (intento {captcha_attempts}): {type(e).__name__}. Reintentando tras breve espera...")
            try:
                driver.execute_script("location.reload();")
            except Exception:
                try:
                    driver.refresh()
                except Exception:
                    pass
            time.sleep(1.0)
            touch_progress()
            continue

        try:
            username_input.clear()
            username_input.send_keys(USERNAME)
            password_input.clear()
            password_input.send_keys(PASSWORD)
        except Exception:
            pass
        touch_progress()

        captcha_img = None
        try:
            captcha_img = driver.find_element(By.XPATH, "//input[@id='idCodigo']/preceding::img[1]")
        except Exception:
            imgs = driver.find_elements(By.TAG_NAME, "img")
            for img in imgs:
                try:
                    src = (img.get_attribute("src") or "").lower()
                    if "captcha" in src or "verific" in src or "code" in src:
                        captcha_img = img
                        break
                except Exception:
                    continue
            if not captcha_img and imgs:
                try:
                    parent = captcha_input.find_element(By.XPATH, "..")
                    imgs_near = parent.find_elements(By.TAG_NAME, "img")
                    captcha_img = imgs_near[0] if imgs_near else imgs[0]
                except Exception:
                    captcha_img = imgs[0] if imgs else None

        ocr_result = None
        if captcha_img:
            try:
                png_bytes = captcha_img.screenshot_as_png
                ocr_result = ocr_via_nanonets_bytes(model, png_bytes)
            except Exception:
                ocr_result = None

        if not ocr_result:
            print(f"[OCR] Intento {captcha_attempts}: no obtuve texto del captcha.")
            try:
                if captcha_img:
                    driver.execute_script("arguments[0].src = arguments[0].src.split('?')[0] + '?t=' + Date.now();", captcha_img)
                else:
                    driver.execute_script("location.reload();")
            except Exception:
                try:
                    driver.refresh()
                except Exception:
                    pass
            time.sleep(CAPTCHA_RETRY_WAIT)
            touch_progress()
            continue

        captcha_code = ocr_result.strip()
        print(f"[OCR] intento {captcha_attempts}: detectado '{captcha_code}'")
        try:
            try:
                captcha_input.clear()
                captcha_input.send_keys(captcha_code)
            except Exception:
                driver.execute_script("arguments[0].value = arguments[1]; arguments[0].dispatchEvent(new Event('change'));", captcha_input, captcha_code)
        except Exception:
            pass
        touch_progress()

        previous_url = driver.current_url
        try:
            wait.until(EC.element_to_be_clickable((By.ID, "idBtnSubmit"))).click()
            touch_progress()
        except (TimeoutException, WebDriverException):
            try:
                driver.execute_script("document.getElementById('idBtnSubmit').click();")
                touch_progress()
            except Exception:
                pass

        try:
            WebDriverWait(driver, 5).until(EC.url_changes(previous_url))
            captcha_solved = True
        except Exception:
            try:
                WebDriverWait(driver, 3).until(EC.invisibility_of_element_located((By.ID, "idCuenta")))
                captcha_solved = True
            except Exception:
                try:
                    if len(driver.find_elements(By.XPATH, "//a[contains(., 'Inscribirse via Internet')]")) > 0:
                        captcha_solved = True
                    else:
                        captcha_solved = False
                except Exception:
                    captcha_solved = False

        if not captcha_solved:
            print(f"[OCR] intento {captcha_attempts}: parece que el captcha fue incorrecto. Reintentando...")
            try:
                btn_refresh = driver.find_element(By.XPATH, "//a[contains(@onclick,'captcha') or contains(@href,'captcha') or contains(.,'Recargar')]")
                try:
                    driver.execute_script("arguments[0].click();", btn_refresh)
                except Exception:
                    pass
            except Exception:
                try:
                    imgs = driver.find_elements(By.TAG_NAME, 'img')
                    for img in imgs:
                        try:
                            src = (img.get_attribute('src') or '').lower()
                            if 'captcha' in src or 'verific' in src or 'code' in src:
                                driver.execute_script("arguments[0].src = arguments[0].src.split('?')[0] + '?t=' + Date.now();", img)
                                break
                        except Exception:
                            continue
                except Exception:
                    pass
            time.sleep(CAPTCHA_RETRY_WAIT)
            touch_progress()
            continue

        break

    if not captcha_solved:
        try:
            trigger_restart_due_to_page_failure(driver, "OCR failed tras varios intentos")
        except Exception:
            if RESTART_MODE == "hard":
                try:
                    driver.quit()
                except Exception:
                    pass
                os.execv(sys.executable, [sys.executable] + sys.argv)
            else:
                raise

    touch_progress()

    try:
        btn = WebDriverWait(driver, 6).until(EC.element_to_be_clickable((By.XPATH, "//a[contains(., 'Inscribirse via Internet')]")))
        btn.click()
    except (TimeoutException, NoSuchElementException):
        pass
    touch_progress()

    try:
        WebDriverWait(driver, 6).until(EC.presence_of_all_elements_located((By.XPATH, "//table//tr[.//input and .//span]")))
    except Exception:
        pass

    filas = driver.find_elements(By.XPATH, "//table//tr[.//input and .//span]")
    for fila in filas:
        try:
            span = fila.find_element(By.XPATH, ".//span")
            m = re.search(r"\d+", span.text)
            if not m:
                continue
            numero = int(m.group())
            input_elem = fila.find_element(By.XPATH, ".//input")
            if 0 <= numero - 1 < len(CODIGOS_ACCESO):
                input_elem.clear()
                input_elem.send_keys(CODIGOS_ACCESO[numero - 1])
        except Exception:
            continue
    touch_progress()

    try:
        wait.until(EC.element_to_be_clickable((By.ID, "idBtnSubmit"))).click()
    except Exception:
        try:
            driver.execute_script("document.getElementById('idBtnSubmit').click();")
        except Exception:
            pass
    touch_progress()
    try:
        WebDriverWait(driver, 6).until(EC.url_changes(driver.current_url))
    except Exception:
        pass
    touch_progress()

    subject_upper = normalize_text(SUBJECT_NAME)
    lower = "abcdefghijklmnopqrstuvwxyzáéíóúñü"
    upper = "ABCDEFGHIJKLMNOPQRSTUVWXYZÁÉÍÓÚÑÜ"
    inscribirse_xpath_fragment = ".//button[contains(translate(normalize-space(.), '{}', '{}'), 'INSCRIBIRSE')]".format(lower, upper)
    GROUP_LABEL = f"{GROUP_NUMBER} - {GROUP_TEACHER}"
    GROUP_LABEL_NORMAL = normalize_text(GROUP_LABEL)
    enrolled = False
    cycle = 0
    while not enrolled:
        cycle += 1
        try:
            WebDriverWait(driver, 6).until(EC.element_to_be_clickable((By.ID, "idBtnAnadir")))
            driver.execute_script("document.getElementById('idBtnAnadir').click();")
            touch_progress()
        except (TimeoutException, WebDriverException):
            if not click_estado_inscripcion_if_available(driver):
                finish_and_wait(driver, 5, "[ERROR] No pude volver a 'Estado de Inscripción'.")
            time.sleep(0.5)
            continue
        try:
            WebDriverWait(driver, 12).until(EC.invisibility_of_element_located((By.ID, "idIndicadorProcesoAnadir")))
        except Exception:
            pass
        res = submit_subject_js(driver, subject_upper, timeout=4)
        touch_progress()
        if not res:
            if click_estado_inscripcion_if_available(driver):
                time.sleep(0.5)
                continue
            finish_and_wait(driver, 2, "[ERROR] No encontré la materia ni pude volver a estado.")
        if res == 'found-no-button':
            finish_and_wait(driver, 200, "[INFO] La materia aparece pero no tiene botón 'Inscribirse'.")
        target_value = find_group_option_value_js(driver, GROUP_LABEL_NORMAL, GROUP_NUMBER, timeout=3, poll_interval=0.12)
        if not target_value:
            attempts = 0
            while attempts < MAX_REFRESH_ATTEMPTS and not target_value:
                attempts += 1
                try:
                    try:
                        clicked = driver.execute_script("""
                            const a = document.querySelector("a[onclick*='location.reload'], a[onclick*='location.reload()']");
                            if(a){ a.click(); return true; }
                            return false;
                        """)
                        if not clicked:
                            driver.execute_script("location.reload();")
                    except Exception:
                        try:
                            driver.refresh()
                        except Exception:
                            pass
                    target_value = find_group_option_value_js(driver, GROUP_LABEL_NORMAL, GROUP_NUMBER, timeout=2, poll_interval=0.12)
                    if target_value:
                        break
                except Exception:
                    time.sleep(0.12)
            if not target_value:
                click_estado_inscripcion_if_available(driver)
                time.sleep(0.5)
                continue
        try:
            select_grupo = WebDriverWait(driver, 4).until(EC.presence_of_element_located((By.NAME, "grupo")))
        except Exception:
            click_estado_inscripcion_if_available(driver)
            time.sleep(0.5)
            continue
        try:
            driver.execute_script("""
                const select = arguments[0];
                const value = arguments[1];
                select.value = value;
                try{ select.dispatchEvent(new Event('input', {bubbles:true})); }catch(e){}
                try{ select.dispatchEvent(new Event('change', {bubbles:true})); }catch(e){}
                if(window.jQuery) try{ jQuery(select).trigger('change'); }catch(e){}
            """, select_grupo, target_value)
            touch_progress()
        except Exception:
            try:
                Select(select_grupo).select_by_value(target_value)
                touch_progress()
            except Exception:
                click_estado_inscripcion_if_available(driver)
                time.sleep(0.5)
                continue
        try:
            WebDriverWait(driver, 6).until(EC.element_to_be_clickable((By.ID, "idBtnAnadir"))).click()
            touch_progress()
        except Exception:
            try:
                btn = driver.find_element(By.XPATH, "//button[contains(normalize-space(.), 'Inscribirse a la Materia') or contains(., 'Inscribirse a la Materia')]")
                driver.execute_script("arguments[0].click();", btn)
                touch_progress()
            except Exception:
                click_estado_inscripcion_if_available(driver)
                time.sleep(0.5)
                continue
        try:
            WebDriverWait(driver, 6).until(EC.invisibility_of_element_located((By.ID, "idIndicadorProcesoAnadir")))
        except Exception:
            pass
        time.sleep(0.3)
        try:
            driver.find_element(By.NAME, "grupo")
            click_estado_inscripcion_if_available(driver)
            time.sleep(0.5)
            continue
        except NoSuchElementException:
            enrolled = True
            break
    if enrolled:
        finish_and_wait(driver, 0, "[INFO] Inscripción completada.")
    else:
        finish_and_wait(driver, 2, "[INFO] No se logró inscribir.")

def run_with_restarts():
    attempts = 0
    global WATCHDOG_STOP_EVENT
    while attempts < MAX_RESTARTS:
        try:
            driver, wait = create_driver()
            model = init_ocr()
            WATCHDOG_STOP_EVENT = threading.Event()
            wd_thread = threading.Thread(target=start_watchdog, args=(driver, WATCHDOG_STOP_EVENT), daemon=True)
            wd_thread.start()
            try:
                try:
                    main_flow(driver, wait, model)
                finally:
                    if WATCHDOG_STOP_EVENT:
                        WATCHDOG_STOP_EVENT.set()
                        WATCHDOG_STOP_EVENT = None
                try:
                    driver.quit()
                except Exception:
                    pass
                return 0
            except SystemExit as se:
                code = se.code if isinstance(se.code, int) else 0
                if code == 200:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    return 0
                if RESTART_MODE == "hard":
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                else:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    attempts += 1
                    time.sleep(RESTART_BACKOFF)
                    continue
            except PageLoadError:
                try:
                    driver.quit()
                except Exception:
                    pass
                attempts += 1
                if RESTART_MODE == "hard":
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                else:
                    time.sleep(RESTART_BACKOFF)
                    continue
            except Exception:
                traceback.print_exc()
                try:
                    driver.quit()
                except Exception:
                    pass
                attempts += 1
                time.sleep(RESTART_BACKOFF)
                continue
        except Exception:
            traceback.print_exc()
            attempts += 1
            time.sleep(RESTART_BACKOFF)
            continue
    if RESTART_MODE == "hard":
        os.execv(sys.executable, [sys.executable] + sys.argv)
    else:
        sys.exit(1)

if __name__ == "__main__":
    run_with_restarts()
