"""
RGB lučka z detekcijo ploska in spletnim upravljanjem
Naprava: Raspberry Pi Pico 2 W
"""

import time
import network
import uasyncio as asyncio
from machine import Pin, PWM

WIFI_SSID = "U116"
WIFI_PASSWORD = "ucilnica116"

PIN_R = 15
PIN_G = 14
PIN_B = 13

PIN_KNOCK = 16

# Detekcija ploska
DOUBLE_CLAP_WINDOW = 0.6  # sekunde med dvema ploskoma
DEBOUNCE_MS = 80          # ignoriramo signale, ki pridejo prehitro skupaj

pwm_r = PWM(Pin(PIN_R))
pwm_g = PWM(Pin(PIN_G))
pwm_b = PWM(Pin(PIN_B))

pwm_r.freq(1000)
pwm_g.freq(1000)
pwm_b.freq(1000)

knock_pin = Pin(PIN_KNOCK, Pin.IN)

led_state = False           # ali je luč prižgana
led_color = {'r': 255, 'g': 255, 'b': 255}  # trenutna barva (0-255)
brightness = 100            # svetlost v % (0-100)

# Časovnik prižgane lučke
on_start_time = 0           # kdaj se je luč prižgala (ms)
total_on_seconds = 0        # skupni čas v trenutnem ciklu

# Detekcija ploska
last_clap_ms = 0            # čas zadnjega ploska
clap_count = 0              # števec ploskov
last_irq_ms = 0             # za debounce



def apply_led():
    """
    Nastavi LED glede na trenutno stanje, barvo in svetlost.
    Pretvorimo 0-255 (barva) * 0-100% (svetlost) v 0-65535 (PWM).
    """
    if not led_state:
        # Ugasnjeno
        pwm_r.duty_u16(0)
        pwm_g.duty_u16(0)
        pwm_b.duty_u16(0)
        return

    # Faktor svetlosti (0.0 - 1.0)
    bright_factor = brightness / 100

    r = int(led_color['r'] * 257 * bright_factor)
    g = int(led_color['g'] * 257 * bright_factor)
    b = int(led_color['b'] * 257 * bright_factor)

    pwm_r.duty_u16(r)
    pwm_g.duty_u16(g)
    pwm_b.duty_u16(b)


def toggle_led():
    """Vklopi/izklopi LED in upravlja časovnik."""
    global led_state, on_start_time, total_on_seconds

    led_state = not led_state

    if led_state:
        # Prižgali smo - začnemo meriti čas
        on_start_time = time.ticks_ms()
        total_on_seconds = 0
    else:
        # Ugasnili smo - shranimo skupni čas
        total_on_seconds = get_on_seconds()

    apply_led()


def get_on_seconds():
    """Vrne čas v sekundah, koliko je luč prižgana v tem ciklu."""
    if led_state:
        elapsed_ms = time.ticks_diff(time.ticks_ms(), on_start_time)
        return elapsed_ms // 1000
    return total_on_seconds


def on_knock(pin):
    """
    Klicano ob signalu iz senzorja (interrupt).
    Štejemo dva ploska v kratkem časovnem oknu = preklop LED.
    """
    global last_clap_ms, clap_count, last_irq_ms

    now = time.ticks_ms()

    # Debounce: ignoriraj signale prehitre po prejšnjem
    if time.ticks_diff(now, last_irq_ms) < DEBOUNCE_MS:
        return
    last_irq_ms = now

    # Preverimo, ali je v oknu za dvojni plosk
    diff_sec = time.ticks_diff(now, last_clap_ms) / 1000

    if diff_sec <= DOUBLE_CLAP_WINDOW:
        clap_count += 1
    else:
        clap_count = 1

    last_clap_ms = now

    if clap_count >= 2:
        toggle_led()
        clap_count = 0


async def wifi_connect():
    """Povežemo se na Wi-Fi omrežje."""
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)

    print("Povezovanje na Wi-Fi...")
    for _ in range(20):
        if wlan.isconnected():
            print("Povezano! IP naslov:", wlan.ifconfig()[0])
            return True
        await asyncio.sleep(1)

    print("Povezava neuspesna!")
    return False



def parse_query(request):
    """Iz HTTP zahteve pridobi URL parametre kot slovar."""
    params = {}
    if "?" in request:
        query = request.split("?")[1].split(" ")[0]
        for pair in query.split("&"):
            if "=" in pair:
                key, value = pair.split("=", 1)
                params[key] = value
    return params


def load_html():
    """Prebere index.html iz datoteke."""
    try:
        with open("index.html", "r") as f:
            return f.read()
    except OSError:
        return "<h1>Napaka: index.html ni najden</h1>"


async def send_response(writer, content_type, body):
    """
    Pošlje HTTP odgovor.
    Na Pico 2 W mora biti vsak write() awaited (awrite).
    HTML pošiljamo v kosih po 512 bytov, ker je RAM omejen.
    """
    header = (
        "HTTP/1.0 200 OK\r\n"
        "Content-Type: {}\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Connection: close\r\n\r\n"
    ).format(content_type)

    await writer.awrite(header)

    CHUNK = 512
    for i in range(0, len(body), CHUNK):
        await writer.awrite(body[i:i + CHUNK])
        await asyncio.sleep(0)  


async def handle_client(reader, writer):
    """Obdela vsako HTTP zahtevo."""
    global led_color, brightness

    try:
        request_line = await reader.readline()
        if not request_line:
            return
        request = request_line.decode()
        print("Zahteva:", request.strip())

        while True:
            line = await reader.readline()
            if line == b"\r\n" or not line:
                break

        if "/toggle" in request:
            toggle_led()
            print("Toggle → LED je:", "ON" if led_state else "OFF")
            await send_response(writer, "application/json", '{"ok":true}')

        elif "/set_color" in request:
            params = parse_query(request)
            try:
                if "r" in params: led_color['r'] = max(0, min(255, int(params['r'])))
                if "g" in params: led_color['g'] = max(0, min(255, int(params['g'])))
                if "b" in params: led_color['b'] = max(0, min(255, int(params['b'])))
            except ValueError:
                pass
            apply_led()
            print("Barva → R:{} G:{} B:{}".format(led_color['r'], led_color['g'], led_color['b']))
            await send_response(writer, "application/json", '{"ok":true}')

        elif "/set_brightness" in request:
            params = parse_query(request)
            try:
                if "v" in params:
                    brightness = max(0, min(100, int(params['v'])))
            except ValueError:
                pass
            apply_led()
            print("Svetlost →", brightness, "%")
            await send_response(writer, "application/json", '{"ok":true}')

        elif "/status" in request:
            body = '{{"on":{},"r":{},"g":{},"b":{},"brightness":{},"seconds":{}}}'.format(
                "true" if led_state else "false",
                led_color['r'], led_color['g'], led_color['b'],
                brightness, get_on_seconds()
            )
            await send_response(writer, "application/json", body)

        else:
            html = load_html()
            await send_response(writer, "text/html", html)

    except Exception as e:
        print("Napaka:", e)
    finally:
        await writer.aclose()



async def main():
    apply_led()

    if not await wifi_connect():
        print("Brez Wi-Fi-ja, ustavljam.")
        return

    knock_pin.irq(trigger=Pin.IRQ_RISING, handler=on_knock)

    print("Streznik pripravljen na portu 80")
    server = await asyncio.start_server(handle_client, "0.0.0.0", 80)
    await server.wait_closed()


try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("Program koncan")
    pwm_r.deinit()
    pwm_g.deinit()
    pwm_b.deinit()