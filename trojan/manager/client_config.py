from base64 import b64encode
from io import BytesIO
from ipaddress import ip_address
import json
from urllib.parse import quote, urlencode

from qrcode import QRCode
from qrcode.exceptions import DataOverflowError


def make_client_config(client, address, port, password, profile_name):
    if client in ("linux", "windows"):
        config = {
            "run_type": "client",
            "local_addr": "127.0.0.1",
            "local_port": 11080 if client == "windows" else 1080,
            "remote_addr": address,
            "remote_port": port,
            "password": [password],
            "log_level": 2,
            "ssl": {
                "verify": True,
                "verify_hostname": True,
                "cert": "cacert.pem" if client == "windows" else "/etc/ssl/certs/ca-certificates.crt",
                "sni": address,
                "alpn": ["http/1.1"],
            },
        }
        return {"config": json.dumps(config, ensure_ascii=False, indent=2) + "\n"}
    try:
        ip = ip_address(address)
    except ValueError:
        ip = None
    host = f"[{address}]" if ip is not None and ip.version == 6 else address
    params = {"security": "tls", "type": "tcp"} if client == "v2rayn" else {}
    if ip is None:
        params["sni" if client == "v2rayn" else "peer"] = address
    uri = f"trojan://{quote(password, safe='')}@{host}:{port}"
    if params:
        uri += "?" + urlencode(params)
    uri += "#" + quote(f"{profile_name} · {address}", safe="")

    qr = QRCode(box_size=8, border=4)
    try:
        qr.add_data(uri)
        qr.make(fit=True)
    except DataOverflowError:
        return {"url": uri, "qr": None}
    png = BytesIO()
    qr.make_image().save(png)
    return {"url": uri, "qr": b64encode(png.getvalue()).decode("ascii")}
