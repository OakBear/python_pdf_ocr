import os
from pdf2image import convert_from_path
##pip install pypdf==3.17.4

import pytesseract
from pypdf import PdfWriter, PdfReader
import io
import sys
import multiprocessing
from typing import List, Tuple, Any




# ---------- Path Configuration (User must verify) ----------
# Please verify these paths on your system before running.
input_dir = r""
output_dir = os.path.join(input_dir, "output")
poppler_path = r"C:\poppler-25.12.0\Library\bin"  
tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# ---------- OCR Configuration ----------
pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
ocr_lang = "eng+chi_sim"  # English and Simplified Chinese

# Ensure output directory exists
os.makedirs(output_dir, exist_ok=True)



OutlineItem = type(None) 




def extract_bookmarks(reader: PdfReader):
    """
    Recursively extracts bookmark information from a PdfReader object.
    It resolves PageObject references to 0-based page indices and records 
    the nesting level for re-creation.
    """
    bookmarks = []
    outlines = reader.outline 

    if not outlines:
        return bookmarks

    def traverse_outline(outline_item, level=0):
        # Handle nested list structure in outlines
        if isinstance(outline_item, list):

            for sub_item in outline_item:
                traverse_outline(sub_item, level+1)
            return

        # Handle actual bookmark entries
        if isinstance(outline_item, dict):
            
            title = getattr(outline_item, 'title', None)
            page_ref = getattr(outline_item, 'page', None)
            page_index = None
            if page_ref is not None:
                try:
                    # Resolve the PageObject to its 0-based index
                    page_index = reader.get_page_number(page_ref)
                except ValueError:
                    print(f"Warning: Could not resolve page index for bookmark '{title}'.", file=sys.stderr) 

            bookmarks.append({
                'title': title,
                'page_index': page_index, # 0-based index
                'level': level 
            })
            
    
    if isinstance(outlines, list):
        for item in outlines:
            traverse_outline(item, 0)
    else:
        traverse_outline(outlines, 0)


    print("Extracted bookmarks:")
    for bm in bookmarks:
        print(f"level={bm['level']} page={bm['page_index']} title={bm['title']}")

    return bookmarks


def _ocr_single_page(page_data: Tuple[int, Any]) -> Tuple[int, bytes]:
    """
    Worker function for the multiprocessing pool. 
    Performs OCR on a single image and returns the page index and the resulting PDF bytes.
    This function runs in a separate process.
    """
    page_index, img = page_data
    
    # pytesseract.pytesseract.tesseract_cmd is inherited by the child process.
    pdf_bytes = pytesseract.image_to_pdf_or_hocr(
        img,
        lang=ocr_lang,
        extension="pdf"
    )
    
    # Return the index along with the data to ensure correct sorting later
    return page_index, pdf_bytes



def ocr_pdf_with_bookmark_preservation(input_pdf, output_pdf):
    """
    Performs OCR on a PDF using multiprocessing to accelerate page processing 
    and preserves the original bookmarks, handling nesting.
    """
    print(f"Processing {os.path.basename(input_pdf)}...")
    
    # --- 1. Read Original PDF to Extract Bookmarks (Synchronous) ---
    original_reader = PdfReader(input_pdf)

    original_bookmarks = extract_bookmarks(original_reader) 

    print(f"-> Extracted {len(original_bookmarks)} bookmarks.")

        
    # --- 2. Convert PDF Pages to Images (Synchronous Pre-step) ---

    print("-> Converting PDF pages to images (using Poppler)...")
    images = convert_from_path(
        input_pdf,
        dpi=600,
        poppler_path=poppler_path
    )


    num_pages = len(images)
    tasks = list(enumerate(images)) # [(0, img0), (1, img1), ...]
    
    # --- 3. Parallel OCR Processing ---
    num_cpus = multiprocessing.cpu_count()
    print(f"-> Starting parallel OCR using {num_cpus} processes for {num_pages} pages...")
    
    # List to store results: (page_index, pdf_bytes)
    ocr_results_unsorted: List[Tuple[int, bytes]] = []

    try:
        with multiprocessing.Pool(processes=num_cpus) as pool:
            # Use imap_unordered for maximum performance
            for i, result in enumerate(pool.imap_unordered(_ocr_single_page, tasks)):
                ocr_results_unsorted.append(result)
                print(f"  -> OCR finished for a page. Total completed: {i + 1}/{num_pages}.")
    except Exception as e:
        print(f"ERROR: Multiprocessing OCR failed: {e}", file=sys.stderr)
        return
    
    # Sort results by the page index (the first element of the tuple)
    ocr_results_sorted = sorted(ocr_results_unsorted, key=lambda x: x[0])
    



    # --- 4. Assemble OCR'd PDF Pages (Synchronous) ---
    writer = PdfWriter()
    
    for _, pdf_bytes in ocr_results_sorted:
        # Read the newly generated PDF page bytes
        reader = PdfReader(io.BytesIO(pdf_bytes))
        # Add the single page to the final writer
        writer.add_page(reader.pages[0])
    
    # --- 5. Re-add Bookmarks (with Nesting) ---
    parent_stack = []

    for b in original_bookmarks:
        level = b["level"]
        page_index = b["page_index"]

        while parent_stack and parent_stack[-1][0] >= level:
            parent_stack.pop()

        parent = parent_stack[-1][1] if parent_stack else None

        bookmark = writer.add_outline_item(
            title=b["title"],
            page_number=page_index,
            parent=parent
        )

        parent_stack.append((level, bookmark))


        

    # --- 6. Write Output File ---
    try:
        with open(output_pdf, "wb") as f:
            writer.write(f)
        print(f"-> Successfully saved OCR'd PDF to: {output_pdf}")
    except Exception as e:
        print(f"ERROR: Failed to write output PDF: {e}", file=sys.stderr)


# --- Batch Processing Call ---
if __name__ == "__main__":
    # This block ensures that multiprocessing is compatible with various OS (especially Windows)
    print("Starting Accelerated OCR batch processing...")
    
    for filename in os.listdir(input_dir):
        if not filename.lower().endswith(".pdf"):
            continue

        input_path = os.path.join(input_dir, filename)
        name, ext = os.path.splitext(filename)
        # Append _ocred to the filename
        output_path = os.path.join(output_dir, f"{name}_ocred{ext}")

        # Use the new function
        ocr_pdf_with_bookmark_preservation(input_path, output_path) 

    print("\nAll PDFs processed.")
