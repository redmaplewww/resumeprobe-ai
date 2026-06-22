from setuptools import setup, find_packages

setup(
    name="resumeprobe-ai",
    version="2.8.0",
    description="AI technical resume screening assistant with GUI, CLI, reports, and evidence detectors",
    author="ResumeProbe AI contributors",
    python_requires=">=3.10",
    packages=find_packages(),
    install_requires=[
        "openai>=1.0.0",
        "pdfplumber>=0.10.0",
        "pymupdf>=1.24.0",
        "fpdf2>=2.7.0",
    ],
    entry_points={
        "console_scripts": [
            "resume-review=cli:main",
        ],
    },
)
