"""Real Chromium smoke test against a temporary, isolated seeded application.

Run from the project root: .venv/bin/python -m tests.browser_smoke
"""
import logging
import os
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from backend.app import create_app


def run():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    screenshots = Path("docs/screenshots")
    screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        app=create_app({"DATA_FILE":str(Path(directory)/"store.json"), "JWT_SECRET":"browser-test-secret-at-least-32-bytes"})
        server=make_server("127.0.0.1",0,app)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL"))
                context=browser.new_context(viewport={"width":1440,"height":1000})
                # Verify the local CSS fallback; the application remains usable without CDN access.
                context.route("https://**/*",lambda route:route.abort())
                page=context.new_page()
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                def login(username,password):
                    page.goto(base+"/login.html")
                    page.get_by_label("Username",exact=True).fill(username)
                    page.get_by_label("Password",exact=True).fill(password)
                    page.locator("#submit-auth").click()
                    expect(page.get_by_role("heading",name="Overview",exact=True)).to_be_visible()

                page.goto(base+"/login.html")
                page.screenshot(path=str(screenshots/"login.png"),full_page=True)
                login("admin","Admin123!")
                page.screenshot(path=str(screenshots/"dashboard.png"),full_page=True)
                page.get_by_role("link",name="New shipment",exact=True).click()
                page.get_by_label("Customer *").select_option(label="customer")
                for prefix in ("sender","receiver"):
                    page.locator('#'+prefix+'Name').fill('Browser Test '+prefix)
                    page.locator('#'+prefix+'Phone').fill('91234567')
                    page.locator('#'+prefix+'Address').fill('Test Road, Kowloon, Hong Kong')
                page.get_by_role("button",name="Create shipment",exact=True).click()
                expect(page.get_by_text("Shipment created successfully.",exact=True)).to_be_visible()
                detail_url=page.url.split('&')[0]
                page.get_by_text("Edit shipment details", exact=True).click()
                page.locator("#receiverAddress").fill("Updated delivery address, Kowloon")
                page.get_by_role("button", name="Save shipment details").click()
                expect(page.get_by_text("Shipment details updated.", exact=True)).to_be_visible()
                page.get_by_label("Location *").fill('Test Distribution Centre')
                page.get_by_label("Description *").fill('<script>alert("xss")</script>Tracking record')
                page.get_by_role("button",name="Add event",exact=True).click()
                expect(page.locator('#timeline')).to_contain_text('<script>alert("xss")</script>Tracking record')
                page.get_by_label("Next status").select_option(label="In transit")
                page.get_by_role("button",name="Update status",exact=True).click()
                expect(page.get_by_text("Shipment status updated.",exact=True)).to_be_visible()
                expect(page.locator('.badge')).to_have_text('In transit')
                page.screenshot(path=str(screenshots/"order-detail.png"),full_page=True)
                page.get_by_role("link",name="Outlet management",exact=True).click()
                page.get_by_label('Outlet name *').fill('Browser Test Outlet')
                page.get_by_label('Outlet address *').fill('Test Road, Hong Kong')
                page.get_by_role('button',name='Save outlet').click()
                row=page.get_by_role('row').filter(has_text='Browser Test Outlet')
                expect(row).to_be_visible()
                row.get_by_role('button',name='Edit').click()
                page.get_by_label('Manager').fill('Test Manager')
                page.get_by_role('button',name='Save outlet').click()
                expect(row).to_contain_text('Test Manager')
                page.once('dialog',lambda dialog:dialog.accept())
                row.get_by_role('button',name='Delete').click()
                expect(row).to_have_count(0)
                page.get_by_role('button',name='Sign out').click()
                login('customer','Customer123!')
                expect(page.get_by_role('link',name='New shipment',exact=True)).to_have_count(0)
                page.goto(detail_url)
                expect(page.locator('#timeline')).to_contain_text('Test Distribution Centre')
                expect(page.get_by_text("Updated delivery address, Kowloon", exact=False)).to_be_visible()
                expect(page.get_by_text("Edit shipment details", exact=True)).to_have_count(0)
                expect(page.get_by_role('button',name='Add event')).to_have_count(0)
                page.set_viewport_size({'width':390,'height':844})
                page.screenshot(path=str(screenshots/'customer-mobile.png'),full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile page overflow'
                page.goto(base+'/order-add.html')
                expect(page.get_by_role('alert')).to_contain_text('Only administrators')
                page.get_by_role('button',name='Sign out').click()
                login('customer2','Customer123!')
                page.goto(detail_url)
                expect(page.get_by_role('alert')).to_contain_text('You do not have access')
                page.get_by_role('button',name='Sign out').click()
                page.get_by_role('button',name='Register').click()
                page.get_by_label('Username',exact=True).fill('browser_new')
                page.get_by_label('Password',exact=True).fill('Browser123!')
                page.get_by_role('button',name='Register customer account').click()
                expect(page.get_by_role('alert')).to_contain_text('Registration successful.')
                login('browser_new','Browser123!')
                expect(page.get_by_text('No matching shipments found.')).to_be_visible()
                page.get_by_role('button',name='Sign out').click()
                login('admin','Admin123!')
                page.goto(detail_url)
                page.once('dialog',lambda dialog:dialog.accept())
                page.get_by_role('button',name='Delete this shipment').click()
                expect(page.get_by_role('heading',name='Shipments',exact=True)).to_be_visible()
                assert not errors, errors
                browser.close()
                print('PASS: login, registration, dashboard, create/order ownership, timeline/XSS escaping, status, outlet CRUD, customer restrictions, mobile layout, delete; no JavaScript errors. CDN blocked intentionally.')
        finally:
            server.shutdown()
            thread.join(timeout=5)


if __name__ == '__main__':
    run()
