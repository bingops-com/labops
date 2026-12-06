"""Synthetic native DOCX/PDF acceptance through a loopback-only port-forward."""
import argparse
import html
import io
import json
from http.cookies import SimpleCookie
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from zipfile import ZipFile


def document():
    result = io.BytesIO()
    with ZipFile(result, "w") as archive:
        archive.writestr("[Content_Types].xml", '''<?xml version="1.0"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>''')
        archive.writestr("_rels/.rels", '''<?xml version="1.0"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>''')
        archive.writestr("word/document.xml", '''<?xml version="1.0"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>LabOps DOCX to PDF verification</w:t></w:r></w:p>
<w:p><w:r><w:t>Synthetic document. No user files or credentials.</w:t></w:r></w:p>
<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>
</w:body></w:document>''')
    return result.getvalue()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    parsed = urlsplit(args.origin)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment):
        parser.error("origin must be an HTTP loopback port-forward")
    origin = args.origin.rstrip("/")
    opener = build_opener(NoRedirect())
    cookies = SimpleCookie()

    def request(path, data=None, content_type=None):
        headers = {"Cookie": "; ".join(f"{k}={v.value}" for k, v in cookies.items())}
        if content_type:
            headers["Content-Type"] = content_type
        req = Request(origin + path, data=data, headers=headers)
        try:
            response = opener.open(req, timeout=30)
        except HTTPError as error:
            if error.code not in {302, 303}:
                # Do not log response bodies, session IDs or download URLs.
                raise RuntimeError(f"application HTTP failure: {error.code}") from None
            response = error
        with response:
            for value in response.headers.get_all("Set-Cookie", []):
                cookies.load(value)
            return response.status, response.read()

    job = None
    try:
        status, _ = request("/")
        assert status == 200 and "jobId" in cookies, "job session was not created"
        job = cookies["jobId"].value
        assert job.isdigit(), "invalid job session"
        filename = "labops-synthetic.docx"
        boundary = "LabOps" + uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{filename}\"\r\nContent-Type: "
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n").encode()
        body += document() + f"\r\n--{boundary}--\r\n".encode()
        status, _ = request("/upload", body, f"multipart/form-data; boundary={boundary}")
        assert status == 200, "DOCX upload failed"
        form = urlencode({"convert_to": "pdf,libreoffice", "file_names": json.dumps([filename])})
        status, _ = request("/convert", form.encode(), "application/x-www-form-urlencoded")
        assert status in {302, 303}, "conversion was not accepted"
        print("DOCX uploaded; waiting for LibreOffice PDF conversion", flush=True)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            _, result = request("/results/" + job)
            links = re.findall(r'href="(/download/[^"<>]+)"', result.decode())
            if links:
                _, pdf = request(html.unescape(links[0]))
                assert pdf.startswith(b"%PDF-") and len(pdf) > 1000, "invalid PDF download"
                pages = len(re.findall(rb"/Type\s*/Page\b", pdf))
                assert pages == 1, "synthetic PDF should have one page"
                if args.output:
                    args.output.write_bytes(pdf)
                print(f"PASS: DOCX upload, LibreOffice conversion, PDF download ({pages} page, {len(pdf)} bytes)")
                return
            time.sleep(1)
        raise RuntimeError("LibreOffice conversion did not produce a PDF within 60 seconds")
    finally:
        if job:
            request("/delete/" + job, b"", "application/x-www-form-urlencoded")


if __name__ == "__main__":
    main()
