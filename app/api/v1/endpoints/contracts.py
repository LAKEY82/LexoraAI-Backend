from fastapi import (
    APIRouter,
    UploadFile,
    File,
    HTTPException,
    status,
    Depends,
    Query
)

from app.schemas.contract import (
    ContractUploadResponse,
    ContractListResponse,
    ContractDeleteResponse
)

from app.api.dependencies import get_current_user

from app.services.document_service import (
    save_uploaded_document,
    delete_uploaded_document
)

from app.services.contract_service import (
    ContractInUseError,
    create_contract,
    void_contract,
    list_contracts,
    count_contracts
)

from app.services.contract_extraction_service import (
    extract_contract_document
)

from app.schemas.extraction import (
    ExtractionResponse,
    ExtractionMetadataResponse,
    ExtractionChunkResponse
)

from app.services.extraction_retreival_service import (
    get_contract_extraction
)

router = APIRouter()
#Get all the contracts details for the user
# GET /api/v1/contracts
@router.get(
    "/",
    response_model=ContractListResponse
)
async def retrieve_contracts(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: dict = Depends(get_current_user)
):
    """
    Retrieve contracts belonging to the authenticated user.
    Supports pagination.
    """

    user_id = current_user["user_id"]

    contracts = await list_contracts(
        user_id=user_id,
        limit=limit,
        skip=skip
    )

    total = await count_contracts(
        user_id=user_id
    )

    return {
        "contracts": contracts,
        "total": total,
        "limit": limit,
        "skip": skip
    }
#Upload the contract to Supabase and save metadata in MongoDB
@router.post(
    "/upload",
    response_model=ContractUploadResponse,
    status_code=status.HTTP_201_CREATED
)
async def upload_contract(
     file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    """
    Upload a contract to Supabase and save metadata in MongoDB.
    """

    storage_path = None

    try:

        # Step 1: Upload document to Supabase.
        upload_result = await save_uploaded_document(file)

        storage_path = upload_result["storage_path"]

        # Step 2: Save metadata in MongoDB.
        contract = await create_contract(
            contract_data=upload_result,
            user_id=current_user["user_id"]
        )

        # Step 3: Return the saved contract.
        # create_contract already returns it in API format (serialized).
        return contract

    except ValueError as error:

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )

    except RuntimeError:

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Document storage service is unavailable."
        )

    except Exception as error:

        # Remove uploaded file if database insertion failed.
        if storage_path:

            try:
                await delete_uploaded_document(storage_path)

            except Exception:
                print(
                    f"CRITICAL: Orphaned Supabase file: {storage_path}"
                )

        print(f"Contract upload failed: {error}")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to save contract."
        )

    finally:

        await file.close()

#POST /api/v1/contracts/{contract_id}/extract
@router.post("/{contract_id}/extract")
async def extract_contract(
    contract_id: str,
    current_user: dict = Depends(get_current_user)
):
    try:
        result = await extract_contract_document(
            contract_id=contract_id,
            user_id=current_user["user_id"]
        )

        return result

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Contract not found."
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Contract extraction failed."
        )

#Contract retreival endpoint

@router.get(
    "/{contract_id}/extraction",
    response_model=ExtractionResponse
)
async def retrieve_contract_extraction(
    contract_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: dict = Depends(get_current_user)
):
    result = await get_contract_extraction(
        contract_id=contract_id,
        user_id=current_user["user_id"],
        skip=skip,
        limit=limit
    )

    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contract not found."
        )

    contract = result["contract"]
    extraction = contract.get("extraction", {})

    return {
        "contract_id": contract["contract_id"],
        "original_filename": contract["original_filename"],
        "extraction": {
            "status": extraction.get("status", "pending"),
            "extraction_id": extraction.get("extraction_id"),
            "page_count": extraction.get("page_count"),
            "word_count": extraction.get("word_count"),
            "chunk_count": result["total_chunks"],
            "error": extraction.get("error")
        },
        "chunks": result["chunks"],
        "total_chunks": result["total_chunks"],
        "skip": result["skip"],
        "limit": result["limit"]
    }


# DELETE /api/v1/contracts/{contract_id}
@router.delete(
    "/{contract_id}",
    response_model=ContractDeleteResponse
)
async def remove_contract(
    contract_id: str,
    current_user: dict = Depends(get_current_user)
):
    """
    Soft-delete a contract: it and its analyses, obligations and
    lifecycle records are marked voided and hidden everywhere. The
    stored file and data are kept.
    """

    try:
        result = await void_contract(
            contract_id=contract_id,
            user_id=current_user["user_id"],
        )

    except ContractInUseError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        )

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contract not found."
        )

    return result
