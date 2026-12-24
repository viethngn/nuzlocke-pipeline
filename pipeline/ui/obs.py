"""Stop the OBS recording a fixed time after an end card shows."""
import os


def _connect():
    import obsws_python  # lazy: only needed with --auto-stop

    return obsws_python.ReqClient(
        host="localhost", port=4455, password=os.environ.get("OBS_WS_PASSWORD"), timeout=3
    )


class AutoStop:
    def __init__(self, connect=None, delay=45, log=print):
        self.connect = connect or _connect
        self.delay = delay
        self.log = log
        self._stopped_for = None  # shown_at of the card already handled

    def check(self, shown_at, now):
        """Stop the recording once per shown card, `delay` seconds after it showed."""
        if shown_at is None or shown_at == self._stopped_for or now - shown_at < self.delay:
            return False
        self._stopped_for = shown_at  # also on failure: never retry/spam for the same card
        try:
            client = self.connect()
            status = client.get_record_status()
            if not status.output_active:
                self.log("OBS auto stop skipped: no recording is running")
                return False
            if status.output_duration < self.delay * 1000:  # ms; the user already started the next one by hand
                self.log("OBS auto stop skipped: this recording started after the end card")
                return False
            client.stop_record()
        except Exception as e:
            # type name only: the message may echo connection details
            self.log(f"OBS auto stop failed ({type(e).__name__}); stop the recording by hand")
            return False
        return True
