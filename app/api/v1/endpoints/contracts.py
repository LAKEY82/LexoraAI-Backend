from fastapi import (
    APIRouter,
    UploadFile,
    File,
    HTTPException,
    status,
    Depends
)

from app.schemas.contract import ContractUploadResponse

from app.api.dependencies import get_current_user

from app.services.document_service import (
    save_uploaded_document,
    delete_uploaded_document
)

from app.services.contract_service import (
    create_contract
)


router = APIRouter()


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