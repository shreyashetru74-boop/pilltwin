"""Upload the Polly pronunciation lexicon. Run once after `sam deploy`, in the same region.

  python scripts/put_lexicon.py                 # upload
  python scripts/put_lexicon.py --compare       # also write with.mp3 / without.mp3 to listen to

Polly applies lexicon changes with eventual consistency, so upload it at deploy time,
a few minutes before recording, never inside a request.
"""
import argparse
import pathlib

import boto3

NAME = "MedNamesHi"     # must match POLLY_LEXICON in template.yaml; [0-9A-Za-z]{1,20}
PLS = pathlib.Path(__file__).resolve().parent.parent / "lexicon" / "medicine_names_hi.pls"
SAMPLE = "ध्यान दीजिए। Dolo 650, Combiflam और Crocin 650, तीनों में Paracetamol है।"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--compare", action="store_true")
    a = p.parse_args()
    polly = boto3.client("polly")
    polly.put_lexicon(Name=NAME, Content=PLS.read_text(encoding="utf-8"))
    attrs = polly.get_lexicon(Name=NAME)["LexiconAttributes"]
    print(f"uploaded {NAME}: {attrs['LexemesCount']} entries, language {attrs['LanguageCode']}")
    if a.compare:
        for label, lex in (("with", [NAME]), ("without", [])):
            audio = polly.synthesize_speech(Text=SAMPLE, VoiceId="Kajal", Engine="neural",
                                            LanguageCode="hi-IN", OutputFormat="mp3",
                                            LexiconNames=lex)
            pathlib.Path(f"{label}.mp3").write_bytes(audio["AudioStream"].read())
        print("wrote with.mp3 and without.mp3; if the lexicon is not applied yet, wait a few minutes")


if __name__ == "__main__":
    main()
