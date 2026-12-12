import os
import re
import unicodedata
from contextlib import contextmanager

import httpx


class QueueError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Resposta HTTP {status}")


class HttpQueue:
    def __init__(self, base, protocol, timeout, attempts, max_items=0):
        self.base = f"{base}/api/listagem-paciente-candidato/{protocol}"
        self.timeout = timeout
        self.attempts = attempts
        self.max_items = max_items

    def request(self, method, suffix=""):
        for attempt in range(1, self.attempts + 1):
            try:
                response = httpx.request(method, self.base + suffix, timeout=self.timeout)
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == self.attempts:
                    raise
                continue
            if response.status_code >= 500 and attempt < self.attempts:
                continue
            return response
        raise RuntimeError("Sem resposta")

    def pending(self):
        response = self.request("GET")
        if response.status_code != 200:
            raise QueueError(response.status_code)
        items = response.json()["Itens"]
        pending = [i for i in items if i["Removido"] is False]
        return pending[:self.max_items] if self.max_items > 0 else pending

    def remove(self, order):
        response = self.request("PUT", f"/remover/{order}")
        if response.status_code == 409:
            # Neste endpoint a especificação reserva 409 para item já removido.
            return
        if not 200 <= response.status_code < 300:
            raise QueueError(response.status_code)


class Demo:
    def __init__(self, count=10):
        self.items = {
            i: {"Ordem": i, "Paciente": f"Pessoa Demo {i}", "Data": "2027-03-17",
                "Hora": "17:00", "CrmMedico": "123-SP", "Medico": "Dra. Demo",
                "TipoConsulta": "Retorno", "Removido": False}
            for i in range(1, count+1)
        }
        self.booked = set()

    def pending(self):
        return list(self.items.values())

    def remove(self, order):
        del self.items[order]

    @contextmanager
    def session(self):
        yield self

    def confirmed(self, item):
        return item["Ordem"] in self.booked

    def schedule(self, item):
        self.booked.add(item["Ordem"])


def normalize(s):
    chars = unicodedata.normalize("NFKD", s)
    return " ".join("".join(c for c in chars if not unicodedata.combining(c)).lower().split())


class SeleniumSite:
    """Seletores iniciais ajustáveis ao DOM da plataforma; não pressupõe acesso autenticado."""
    def __init__(self, driver, base, protocol, timeout):
        from selenium.webdriver.support.ui import WebDriverWait
        self.driver, self.base, self.protocol = driver, base, protocol
        self.wait = WebDriverWait(driver, timeout)

    @classmethod
    @contextmanager
    def session(cls, base, protocol, timeout, headless):
        from selenium import webdriver
        from selenium.webdriver.chrome.service import Service
        browser = os.getenv("RPA_BROWSER", "chrome").lower()
        if browser == "edge":
            opts = webdriver.EdgeOptions()
            create_driver = webdriver.Edge
            service_args = {}
        elif browser == "chrome":
            opts = webdriver.ChromeOptions()
            create_driver = webdriver.Chrome
            service_args = {"service": Service(os.getenv("CHROMEDRIVER"))}
            if os.getenv("CHROME_BINARY"):
                opts.binary_location = os.environ["CHROME_BINARY"]
        else:
            raise ValueError("RPA_BROWSER deve ser chrome ou edge")
        if headless:
            opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1440,960")
        opts.add_argument("--disable-dev-shm-usage")
        driver = create_driver(options=opts, **service_args)
        try:
            driver.set_page_load_timeout(timeout)
            site = cls(driver, base, protocol, timeout)
            site.open()
            yield site
        finally:
            driver.quit()

    def find(self, css, scope=None):
        return (scope or self.driver).find_elements("css selector", css)

    def control(self, css, caption, scope=None, exact=True):
        key = normalize(caption)

        def match(_):
            for element in self.find(css, scope):
                if not element.is_displayed() or not element.is_enabled():
                    continue
                label = normalize(element.text or element.get_attribute("aria-label") or "")
                if label == key or (not exact and key in label):
                    return element
            return False

        return self.wait.until(match)

    def field(self, key, fallback):
        def match(_):
            for elem in self.find(fallback):
                if elem.is_displayed():
                    return elem
            for elem in self.find("label"):
                if normalize(elem.text).startswith(normalize(key)):
                    link = elem.get_attribute("for")
                    choices = self.driver.find_elements("id", link) if link else self.find("input,select,[role='combobox'],button", elem)
                    for option in choices:
                        if option.is_displayed():
                            return option
            return False
        return self.wait.until(match)

    @staticmethod
    def fill(elem, value):
        from selenium.webdriver.common.keys import Keys
        kind = elem.get_attribute("type")
        if kind in {"date", "time"}:
            # Inputs nativos são segmentados e a ordem de teclas varia por locale.
            # Use o setter do navegador e eventos para notificar o formulário.
            elem.parent.execute_script("""
                const el=arguments[0], value=arguments[1];
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')
                    .set.call(el, value);
                el.dispatchEvent(new Event('input', {bubbles:true}));
                el.dispatchEvent(new Event('change', {bubbles:true}));
            """, elem, value)
            if elem.get_attribute("value") != value:
                raise ValueError("Data ou hora rejeitada pelo campo")
        else:
            elem.click()
            elem.send_keys(Keys.CONTROL, "a")
            elem.send_keys(value)

    def open(self):
        self.driver.get(self.base)
        self.control("#btn-agendar-consulta", "Agendar Consulta").click()
        p = self.field("Protocolo", "#input-protocolo")
        self.fill(p, self.protocol)
        self.control("#btn-validar-protocolo", "Acessar agendamento").click()
        self.field("Paciente", "input[name='paciente' i],input[placeholder*='paciente' i]")

    def confirmed(self, item):
        # Só retorna False quando há uma lista observável e completa, ou estado
        # vazio explícito. Não confunda uma tela ainda carregando com lista vazia.
        date = item["Data"][:10]
        human_date = "/".join(reversed(date.split("-"))) if "-" in date else date
        keys = [normalize(str(item[k])) for k in ("Paciente", "Hora", "TipoConsulta")]
        doctors = [normalize(str(item[k])) for k in ("Medico", "CrmMedico")]
        for row in self.find("tr, [data-consulta], [data-agendamento]"):
            line = normalize(row.text)
            if (row.is_displayed() and all(k in line for k in keys)
                    and any(d and d in line for d in doctors)
                    and (date in line or human_date in line)):
                return True
        body = normalize(self.driver.find_element("tag name", "body").text)
        if re.search(r"(nenhum(a)? (agendamento|consulta)|sem consultas agendadas)", body):
            return False
        # A tabela da plataforma agrupa paciente e data/hora em tres colunas.
        for table in self.find("#tabela-agendamentos"):
            headers = [normalize(c.text) for c in self.find("th", table)]
            if headers != ["#", "paciente", "quando"] or not table.is_displayed():
                continue
            rows = self.find("tbody tr", table)
            if not rows or "carregando" in body:
                return None
            for row in rows:
                cells = self.find("td", row)
                if len(cells) != 3 or not row.is_displayed():
                    return None
                patient = cells[1].text.splitlines()
                if not patient or not cells[2].text.strip():
                    return None
                if normalize(patient[0]) == normalize(str(item["Paciente"])):
                    # A linha pode corresponder a esta consulta. Sem match completo,
                    # a verificacao acima nao autoriza agendar nem dar baixa.
                    return None
            if not any(x.is_displayed() and x.is_enabled() and
                       "proxima" in normalize(x.text or x.get_attribute("aria-label") or "")
                       for x in self.find("button,a")):
                return False
        tables = self.find("table")
        for table in tables:
            headers = normalize(" ".join(c.text for c in self.find("th", table)))
            if all(k in headers for k in ("paciente", "data", "hora", "medico", "tipo")):
                paged = any(x.is_displayed() and x.is_enabled() and
                            "proxima" in normalize(x.text or x.get_attribute("aria-label") or "")
                            for x in self.find("button,a"))
                if table.is_displayed() and "carregando" not in body and not paged:
                    return False
        return None

    def choose(self, field, query, wanted):
        from selenium.webdriver.support.ui import Select
        if field.tag_name == "select":
            for option in Select(field).options:
                if normalize(wanted) in normalize(option.text):
                    option.click()
                    return
            raise ValueError("Opção não localizada")
        field.click()
        boxes = [x for x in self.find("input[role='combobox'], [role='listbox'] input, [role='dialog'] input")
                 if x.is_displayed() and x.is_enabled()]
        if field.tag_name == "input":
            self.fill(field, query)
        elif boxes:
            self.fill(boxes[-1], query)
        self.control("[role='option'],[role='listbox'] button, [cmdk-item]", wanted, exact=False).click()

    def schedule(self, item):
        self.fill(self.field("Paciente", "input[name='paciente' i],input[placeholder*='paciente' i]"), item["Paciente"])
        self.fill(self.field("Data", "input[type=date]"), item["Data"][:10])
        self.fill(self.field("Hora", "input[type=time]"), item["Hora"][:5])
        self.choose(self.field("Médico", "[name='medico' i], [aria-label='Médico' i]"), item["CrmMedico"], item["Medico"])
        self.choose(self.field("Tipo de Consulta", "[name*='tipoconsulta' i]"), item["TipoConsulta"], item["TipoConsulta"])
        notice_css = "[role='alert'],[role='status'],[data-sonner-toast],.toast"
        previously_visible = {
            (notice.id, normalize(notice.text)) for notice in self.find(notice_css)
            if notice.is_displayed()
        }
        self.control("button,[role='button']", "Agendar").click()
        self.control("[role='dialog'] button,[role='alertdialog'] button,button", "Confirmar").click()

        def success(_):
            if self.confirmed(item) is True:
                return True
            notices = self.find(notice_css)
            return any(el.is_displayed() and (el.id, normalize(el.text)) not in previously_visible
                       and re.search(
                r"(consulta agendada|agendamento (confirmado|realizado) com sucesso)",
                normalize(el.text)) for el in notices)

        self.wait.until(success)
