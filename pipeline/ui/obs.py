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
            self.connect().stop_record()
        except Exception as e:
            # type name only: the message may echo connection details
            self.log(f"OBS auto stop failed ({type(e).__name__}); stop the recording by hand")
            return False
        return True
